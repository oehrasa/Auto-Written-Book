"""Shared Rich console/rainbow output and data-repo checks."""
from random import randint

from rich.console import Console
from rich.highlighter import Highlighter

from . import config

console = Console(record=True)


class RainbowHighlighter(Highlighter):
    def highlight(self, text):
        for index in range(len(text)):
            text.stylize(f"color({randint(16, 255)})", index, index + 1)


rainbow = RainbowHighlighter()


def ensure_data_repo_exists():
    """Fails loudly (instead of silently writing into the wrong place) if the data repo clone isn't where expected."""
    if not config.DATA_REPO_DIR.exists():
        console.log(f"[bold dark_red]Data repo not found at[/bold dark_red] [underline]{config.DATA_REPO_DIR}[/underline]")
        console.log("[dim bright_black]Clone it first, e.g.:[/dim bright_black]")
        console.log(f"[dim bright_black]  git clone https://github.com/{config.GITHUB_USER}/{config.GITHUB_REPO}.git {config.DATA_REPO_DIR}[/dim bright_black]")
        console.log("[dim bright_black]...or set the ASHURBANIPAL_REPO env var to point at your existing clone.[/dim bright_black]")
        raise SystemExit(0)
