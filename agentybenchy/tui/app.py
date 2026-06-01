# agentybenchy/tui/app.py
from __future__ import annotations
import queue
from textual.app import App, ComposeResult
from textual.widgets import Header, Footer, RichLog
from ..observers import QueueObserver
from ..state import initial_state, apply
from .widgets import AgentTable, SummaryBar

class AbyApp(App):
    """Renders RunState live by draining a shared QueueObserver. Orchestration is injected as
    `driver` so the app is testable without tmux. The default driver runs the real runner."""
    CSS = """
    AgentTable { height: 1fr; }
    SummaryBar { height: 3; content-align: center middle; }
    RichLog { height: 8; border: round $panel; }
    """
    BINDINGS = [("q", "quit", "Quit")]

    def __init__(self, benchmark, adapters, opts, driver=None, opts_by_agent=None):
        super().__init__()
        self.benchmark = benchmark
        self.adapters = adapters            # list[(name, adapter)]
        self.opts = opts
        self.opts_by_agent = opts_by_agent or {}
        self.obs = QueueObserver()
        names = tuple(name for name, _ in adapters)
        self.state = initial_state(getattr(benchmark, "name", "benchmark"), names)
        self._results = []
        self._completed = 0                 # agents whose run() returned OR raised (drives exit)
        self._exited = False
        self._run_driver = driver or self._default_driver

    # --- public entry used by the CLI ---
    def run_blocking(self):
        self.run()
        return self._results

    # --- orchestration ---
    def _default_driver(self):
        from ..runner import run
        from ..events import SeqSource
        seq = SeqSource()                   # ONE shared sequencer -> globally monotonic seqs
        for _name, adapter in self.adapters:
            try:
                opts = self.opts_by_agent.get(_name, self.opts)
                self._results.append(run(self.benchmark, adapter, opts,
                                         observer=self.obs, seq_source=seq))
            except Exception:
                # run() already emitted an `error` event (reducer marks the agent finished);
                # record a None result so the run can still terminate.
                self._results.append(None)
            finally:
                self._completed += 1

    # --- Textual lifecycle ---
    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        yield SummaryBar(id="summary")
        yield AgentTable(id="table")
        yield RichLog(id="log", highlight=True, markup=True)
        yield Footer()

    def on_mount(self) -> None:
        self.run_worker(self._run_driver, thread=True, name="runner", exit_on_error=False)
        self.set_interval(0.1, self._drain)

    def _drain(self) -> None:
        changed = False
        log = self.query_one("#log", RichLog)
        while True:
            try:
                ev = self.obs.queue.get_nowait()
            except queue.Empty:
                break
            self.state = apply(self.state, ev)
            log.write(self._fmt(ev))
            changed = True
        if changed:
            self.query_one("#table", AgentTable).render_state(self.state)
            self.query_one("#summary", SummaryBar).render_state(self.state)
        # exit once every adapter's run() has returned OR raised (so a failing adapter cannot hang
        # the TUI) and the queue is fully drained.
        if self._completed >= len(self.adapters) and self.obs.queue.empty():
            self._exited = True
            self.exit()

    @staticmethod
    def _fmt(ev) -> str:
        bits = [f"[dim]{ev.seq:>3}[/dim]", ev.kind]
        if ev.agent: bits.append(f"[cyan]{ev.agent}[/cyan]")
        if ev.item_id: bits.append(f"[yellow]{ev.item_id}[/yellow]")
        if ev.data: bits.append(str(ev.data))
        return " ".join(bits)
