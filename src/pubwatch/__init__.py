"""Track new publications by chosen researchers via OpenAlex."""

from .core import Config, Person, State, Work, collect, load_config, merge_versions

__version__ = "0.1.0"
__all__ = ["Config", "Person", "State", "Work", "collect", "load_config", "merge_versions", "__version__"]
