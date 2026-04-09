"""Modal deployment for ghostroom — the AI escape-room competition.

One container per team. Each container runs:
  - ollama (pre-baked qwen2.5:7b from a shared Volume)
  - Xvfb + XFCE4 + x11vnc
  - websockify + noVNC on :6080
  - OpenClaw configured to talk to the local Ollama
  - a score watcher that pushes events to a shared modal.Dict

Each container gets its own public HTTPS URL via `modal.forward(6080)`.
The driver collects URLs off a shared Queue and renders a live scoreboard.

Usage:
    # One-time: build the image (downloads qwen2.5:7b to the Volume)
    modal deploy modal_app.py

    # Single-team dry run
    modal run modal_app.py::run_team_desktop --team test-01 \
        --duration-s 1800 --url-queue-name openclaw-urls-test

    # Full 20-team fleet
    modal run modal_app.py --duration-min 180 --teams-file teams.txt
"""
from __future__ import annotations

import modal

APP_NAME = "ghostroom"
URL_QUEUE_NAME = "ghostroom-urls"
SCORES_DICT_NAME = "ghostroom-scores"

# Shared volume holding ~/.ollama (models live under blobs/, manifests/).
# Populated at build time by `run_function(_prefetch_model)` below, then
# mounted read-write at runtime so every container sees the same weights
# without re-downloading.
#
# We keep the legacy name so existing volume contents (the pre-pulled
# qwen2.5:7b weights, ~5 GB) carry over across the openclaw→ghostroom
# rename and skip a full re-download on the next deploy.
OLLAMA_VOL = modal.Volume.from_name(
    "openclaw-ollama-models", create_if_missing=True
)


MODEL_TAG = "qwen2.5:7b"


def _prefetch_model() -> None:
    """Build-time helper: start ollama, pull the model, shut down.

    Runs inside the image build container. No GPU needed — `ollama pull`
    is a download, not inference.

    We use qwen2.5:7b because Ollama's native /api/chat tool-calling
    protocol produces proper `tool_calls` arrays for this model
    (verified on-container). qwen2.5-coder:7b and qwen3:8b both
    emit tool calls as stringified JSON in the content field, which
    breaks our agent loop. qwen2.5:7b is the current sweet spot for
    open-weights tool-calling at 7B scale in Ollama.
    """
    import os
    import signal
    import subprocess
    import time

    srv = subprocess.Popen(
        ["ollama", "serve"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        preexec_fn=os.setsid,
    )
    try:
        ready = False
        for _ in range(60):
            time.sleep(1)
            r = subprocess.run(
                ["curl", "-sf", "http://localhost:11434/api/tags"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if r.returncode == 0:
                ready = True
                break
        if not ready:
            raise RuntimeError("ollama serve did not become ready during build")
        subprocess.check_call(["ollama", "pull", MODEL_TAG])
    finally:
        try:
            os.killpg(os.getpgid(srv.pid), signal.SIGTERM)
            srv.wait(timeout=10)
        except Exception:
            try:
                srv.kill()
            except Exception:
                pass


image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install(
        # Desktop stack
        "xfce4",
        "xfce4-terminal",
        "xfce4-session",
        "xfdesktop4",
        "mousepad",
        "dbus-x11",
        # X server + remote access
        "xvfb",
        "x11vnc",
        "websockify",
        "novnc",
        # Network + misc utilities
        "curl",
        "ca-certificates",
        "procps",
        "psmisc",
        "jq",
        "less",
        "sudo",
        "gnupg",
        "python3-pip",
        # Puzzle runtime
        "sqlite3",
    )
    # Node 22 LTS from NodeSource. OpenClaw's runtime requires Node 22+
    # (the binary refuses to start on Node 20). Debian's default (Node 18)
    # is also too old for openclaw's postinstall script.
    .run_commands(
        "curl -fsSL https://deb.nodesource.com/setup_22.x | bash -",
        "apt-get install -y nodejs",
    )
    # Ollama (writes /usr/local/bin/ollama)
    .run_commands("curl -fsSL https://ollama.com/install.sh | sh")
    # OpenClaw CLI — pin the version explicitly because the unpinned
    # `openclaw` name can resolve to a squatter `openclaw@0.0.1`
    # placeholder package (it happened on this Modal build).
    .run_commands("npm install -g openclaw@2026.4.9")
    # Bake puzzle + container assets into the image layer
    .add_local_dir("container", "/container", copy=True)
    .add_local_dir("puzzle", "/container/puzzle", copy=True)
    # Download the model into the shared Volume at build time
    .run_function(
        _prefetch_model,
        volumes={"/root/.ollama": OLLAMA_VOL},
        timeout=60 * 60,  # downloading ~5GB can take a while
    )
)

app = modal.App(APP_NAME, image=image)


@app.function(
    gpu="L4",
    timeout=4 * 60 * 60,  # 4h hard ceiling; real lifetime is duration_s
    max_containers=20,
    volumes={"/root/.ollama": OLLAMA_VOL},
)
def run_team_desktop(
    team: str,
    duration_s: int = 3 * 60 * 60,
    url_queue_name: str = URL_QUEUE_NAME,
) -> None:
    """One container per team. Stands up the desktop, tunnels port 6080,
    publishes the noVNC URL to the queue, and sleeps for duration_s."""
    import os
    import subprocess
    import time

    os.environ["GHOSTROOM_TEAM"] = team
    os.environ["OPENCLAW_TEAM"] = team  # legacy alias still read by boot.sh
    os.environ["XDG_CURRENT_DESKTOP"] = "XFCE"

    # Launch the boot script as a detached background process. We inherit
    # stdout/stderr so boot.sh's progress shows up in `modal app logs`
    # (useful for debugging the first few runs).
    boot = subprocess.Popen(
        ["bash", "/container/boot.sh"],
        stdout=None,
        stderr=None,
    )

    # Wait up to 4 minutes for boot.sh to finish warmup + service startup.
    ready = False
    for _ in range(240):
        if os.path.exists("/tmp/ready"):
            ready = True
            break
        if boot.poll() is not None:
            raise RuntimeError(
                f"boot.sh exited early with code {boot.returncode}; "
                "see /var/log/openclaw/boot.log"
            )
        time.sleep(1)
    if not ready:
        raise RuntimeError(
            "container did not reach ready state within 240s; "
            "check /var/log/openclaw/boot.log"
        )

    q = modal.Queue.from_name(url_queue_name, create_if_missing=True)

    with modal.forward(6080) as tunnel:
        base = tunnel.url
        # noVNC auto-connect URL — teams click this and land on the desktop.
        vnc_url = f"{base}/vnc.html?autoconnect=true&resize=remote&quality=6"
        q.put({"team": team, "url": vnc_url, "base": base})
        print(f"[{team}] published URL: {vnc_url}")

        # Hold the tunnel open for the requested duration. The function's
        # timeout= is the hard ceiling above this.
        end = time.time() + duration_s
        while time.time() < end:
            time.sleep(10)


@app.local_entrypoint()
def launch(
    duration_min: int = 240,
    teams_file: str = "teams.txt",
    url_output: str = "urls.txt",
) -> None:
    """Spawn containers, save URLs to disk, and exit.

    This is the resilient flavor for flaky-network scenarios (buses,
    events without great wifi): it does NOT start a scoreboard loop,
    so a dropped connection after URL handoff doesn't matter — the
    containers keep running on Modal for the full `duration_min`.
    Pair with `modal run --detach modal_app.py::launch ...`.
    """
    import pathlib
    import time

    from rich.console import Console
    from rich.table import Table

    teams_path = pathlib.Path(teams_file)
    if not teams_path.exists():
        raise SystemExit(f"teams file not found: {teams_file}")
    teams = [ln.strip() for ln in teams_path.read_text().splitlines() if ln.strip()]
    if not teams:
        raise SystemExit(f"teams file {teams_file} is empty")
    if len(teams) > 20:
        raise SystemExit(f"{len(teams)} teams > 20 (max_containers limit)")

    duration_s = duration_min * 60
    console = Console()
    console.rule(
        f"[bold]ghostroom launch[/]  —  {len(teams)} teams  —  {duration_min} min"
    )

    q = modal.Queue.from_name(URL_QUEUE_NAME, create_if_missing=True)
    scores = modal.Dict.from_name(SCORES_DICT_NAME, create_if_missing=True)
    for t in teams:
        scores[t] = {
            "phase1": None,
            "phase2": None,
            "phase3": None,
            "wrong": 0,
            "last_event": None,
        }

    # Drain stale URLs from any previous runs.
    drained = 0
    while True:
        try:
            msg = q.get(block=False)
            if msg is None:
                break
            drained += 1
        except Exception:
            break
    if drained:
        console.print(f"[dim]drained {drained} stale URLs from queue[/]")

    console.print(f"[dim]spawning {len(teams)} containers (detached)...[/]")
    for t in teams:
        run_team_desktop.spawn(t, duration_s, URL_QUEUE_NAME)

    urls_path = pathlib.Path(url_output)
    urls_path.write_text("# ghostroom URLs — team\turl\n")

    urls: dict[str, dict[str, str]] = {}
    deadline = time.time() + 15 * 60  # 15 min grace for 20 containers
    while len(urls) < len(teams):
        if time.time() > deadline:
            console.print(
                f"[yellow]only got {len(urls)}/{len(teams)} URLs before 15-min timeout — "
                f"remaining containers are still starting[/]"
            )
            break
        try:
            msg = q.get(timeout=30)
        except Exception as exc:
            console.print(f"[dim](queue read hiccup: {exc})[/]")
            time.sleep(5)
            continue
        if msg is None:
            continue
        urls[msg["team"]] = msg
        # Append to urls.txt immediately so partial progress survives a crash.
        with urls_path.open("a") as fh:
            fh.write(f"{msg['team']}\t{msg['url']}\n")
        console.print(f"[green]READY[/] {msg['team']:>10} -> {msg['url']}")

    # Pretty table to stdout.
    console.print()
    tbl = Table(
        title=f"ghostroom — {len(urls)}/{len(teams)} containers ready",
        show_lines=True,
    )
    tbl.add_column("team", style="bold cyan", no_wrap=True)
    tbl.add_column("noVNC URL (click to connect)")
    for t in teams:
        u = urls.get(t, {}).get("url", "[red]NOT READY[/]")
        tbl.add_row(t, u)
    console.print(tbl)

    console.print()
    console.print(
        f"[bold green]URLs saved to:[/] [cyan]{urls_path.resolve()}[/]"
    )
    console.print(
        f"[bold yellow]Kill switch:[/]   [cyan]modal app stop {APP_NAME}[/]"
    )
    console.print(
        f"[bold]Containers run for [cyan]{duration_min} minutes[/] and will keep "
        f"running even if you close this terminal.[/]"
    )
    console.print()


@app.local_entrypoint()
def main(
    duration_min: int = 180,
    teams_file: str = "teams.txt",
) -> None:
    """Driver: spawn 20 team containers, collect URLs, render scoreboard."""
    import datetime as dt
    import pathlib
    import time

    from rich.console import Console
    from rich.table import Table

    teams_path = pathlib.Path(teams_file)
    if not teams_path.exists():
        raise SystemExit(f"teams file not found: {teams_file}")
    teams = [ln.strip() for ln in teams_path.read_text().splitlines() if ln.strip()]
    if not teams:
        raise SystemExit(f"teams file {teams_file} is empty")
    if len(teams) > 20:
        raise SystemExit(f"{len(teams)} teams > 20 (max_containers limit)")

    duration_s = duration_min * 60
    console = Console()
    console.rule(f"[bold]ghostroom[/]  —  {len(teams)} teams, {duration_min} min")

    q = modal.Queue.from_name(URL_QUEUE_NAME, create_if_missing=True)
    scores = modal.Dict.from_name(SCORES_DICT_NAME, create_if_missing=True)
    for t in teams:
        scores[t] = {
            "phase1": None,
            "phase2": None,
            "phase3": None,
            "wrong": 0,
            "last_event": None,
        }

    # Drain any stale URLs from a previous run.
    while True:
        try:
            q.get(block=False)
        except Exception:
            break

    console.print(f"[dim]spawning {len(teams)} containers...[/]")
    for t in teams:
        run_team_desktop.spawn(t, duration_s, URL_QUEUE_NAME)

    urls: dict[str, dict[str, str]] = {}
    deadline = time.time() + 600  # 10 min to get all URLs
    while len(urls) < len(teams):
        if time.time() > deadline:
            console.print(
                f"[yellow]only received {len(urls)}/{len(teams)} URLs "
                "before 10-min timeout[/]"
            )
            break
        try:
            msg = q.get(timeout=30)
        except Exception:
            console.print("[dim]still waiting for containers to report...[/]")
            continue
        urls[msg["team"]] = msg
        console.print(f"[green]READY[/] {msg['team']:>12} -> {msg['url']}")

    # URL table
    url_tbl = Table(title="ghostroom — team URLs", show_lines=True)
    url_tbl.add_column("team", style="bold cyan", no_wrap=True)
    url_tbl.add_column("noVNC URL (click to connect)")
    for t in teams:
        url_tbl.add_row(t, urls.get(t, {}).get("url", "[red]NOT READY[/]"))
    console.print(url_tbl)

    # Live scoreboard
    end = time.time() + duration_s
    while time.time() < end:
        now = dt.datetime.utcnow().strftime("%H:%M:%S")
        sb = Table(title=f"Scoreboard @ {now}Z", show_lines=False)
        sb.add_column("team", style="bold cyan")
        sb.add_column("P1", justify="center")
        sb.add_column("P2", justify="center")
        sb.add_column("P3", justify="center")
        sb.add_column("wrong", justify="right")
        sb.add_column("score", justify="right")

        fmt = lambda v: "-" if v is None else dt.datetime.utcfromtimestamp(v).strftime("%H:%M:%S")

        rows = []
        for t in teams:
            s = scores.get(t) or {}
            p1, p2, p3 = s.get("phase1"), s.get("phase2"), s.get("phase3")
            wrong = int(s.get("wrong", 0))
            phases_done = sum(1 for v in (p1, p2, p3) if v is not None)
            # Rank key: most phases first, earliest total time next, fewest
            # wrong as tiebreaker.
            total_unlock_ts = sum(v for v in (p1, p2, p3) if v is not None)
            rows.append((t, phases_done, total_unlock_ts, wrong, p1, p2, p3))

        # Sort: phases_done DESC, total_unlock_ts ASC, wrong ASC
        rows.sort(key=lambda r: (-r[1], r[2] if r[1] else float("inf"), r[3]))

        for rank, (t, pd, tot, w, p1, p2, p3) in enumerate(rows, 1):
            style = ""
            if pd == 3:
                style = "bold green"
            elif pd == 2:
                style = "green"
            elif pd == 1:
                style = "yellow"
            sb.add_row(
                f"{rank}. {t}",
                fmt(p1),
                fmt(p2),
                fmt(p3),
                str(w),
                f"{pd}/3",
                style=style or None,
            )

        console.clear()
        console.print(url_tbl)
        console.print(sb)
        time.sleep(15)

    console.rule("[bold]event over[/]")
