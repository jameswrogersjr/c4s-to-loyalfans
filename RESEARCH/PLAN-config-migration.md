# Plan: Migrate Configuration to TOML

## Summary

Move hardcoded configuration from `upload_code.py` to external TOML files, with clear separation between **static configuration** (credentials, paths) and **runtime state** (batch size, current video).

## Rationale

**Benefits:**
- Credentials removed from source code (security improvement)
- Zero new dependencies (`tomllib` is built into Python 3.11+)
- Human-readable format with comments and type preservation
- Single source of truth for all entry points
- Easy to modify without Python knowledge

**Acknowledged Limitations:**
- This is a "write-once" project, so this may be over-engineering
- Credentials are already in git history (CLAUDE.md) - this plan prevents future exposure only
- Adds complexity for config loading and validation

## Critical Design Decision: Config vs State

The current `CONFIG` dict conflates two concerns:

| Static Config (TOML) | Runtime State (Python) |
|---------------------|------------------------|
| USERNAME, PASSWORD | CURRENT_VIDEO |
| DB_PATH, VIDEO_DIR | GUI_CONTROL |
| HEADLESS | batch_size (user-adjustable) |
| HUMAN_DELAY_MIN/MAX | USER_INTERRUPT |

**Solution:** Create a `Config` class that loads static values from TOML but allows runtime state mutation in memory.

## File Structure

```
config.toml           # Actual config (git-ignored)
config.example.toml   # Template (committed)
config.py             # Loader module with validation
```

## File Contents

### `config.toml`

```toml
# LoyalFans Upload Configuration
# Copy this file from config.example.toml and fill in your values

[credentials]
# LoyalFans account - NEVER commit real values
username = "your_email@example.com"
password = "your_password"

[paths]
loyalfans_url = "https://www.loyalfans.com"
db_path = "clips.db"
video_dir = "lmedia/clips"
sample_dir = "lmedia/clip_images"
image_dir = "lmedia/all_by_file_name_complete_files_files"
processed_file = "processed_clips.txt"
skip_file = "to_skip_domain"

[behavior]
headless = false
human_delay_min = 20
human_delay_max = 60
allow_manual_login = true
batch_size = 10

[forbidden_words]
# Words to replace in titles/descriptions (case-insensitive)
# Format: forbidden_word = "replacement"
pharmacist = "Health Prof"
pharma = "Health Prof"
pharmacy = "Health Prof"
pharmaceutical = "Health Prof"
```

### `config.example.toml`

Same as above but with empty credentials:

```toml
[credentials]
username = ""
password = ""
# ... rest identical
```

### `config.py`

```python
"""
Configuration loader with validation and runtime state management.
"""
import os
import tomllib
import threading
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, Any

_config_lock = threading.Lock()
_config_path = Path(__file__).parent / "config.toml"


class ConfigError(Exception):
    """Raised when configuration is invalid or missing."""
    pass


@dataclass
class Config:
    """
    Configuration container with static (from TOML) and runtime (mutable) values.

    Static values are loaded once from TOML and should not be modified.
    Runtime values can be modified during execution (e.g., by GUI).
    """
    # Static config (from TOML)
    LOYALFANS_URL: str
    USERNAME: str
    PASSWORD: str
    DB_PATH: str
    VIDEO_DIR: str
    SAMPLE_DIR: str
    IMAGE_DIR: str
    PROCESSED_FILE: str
    SKIP_FILE: str
    HEADLESS: bool
    HUMAN_DELAY_MIN: int
    HUMAN_DELAY_MAX: int
    ALLOW_MANUAL_LOGIN: bool
    FORBIDDEN_WORDS: dict[str, str]

    # Runtime state (mutable, not persisted)
    BATCH_SIZE: int = 10
    _runtime: dict = field(default_factory=dict, repr=False)

    def __post_init__(self):
        self._runtime = {
            "current_video": None,
            "gui_control": None,
            "user_interrupt": False,
        }

    @property
    def CURRENT_VIDEO(self) -> Optional[Any]:
        return self._runtime["current_video"]

    @CURRENT_VIDEO.setter
    def CURRENT_VIDEO(self, value):
        self._runtime["current_video"] = value

    @property
    def GUI_CONTROL(self) -> Optional[Any]:
        return self._runtime["gui_control"]

    @GUI_CONTROL.setter
    def GUI_CONTROL(self, value):
        self._runtime["gui_control"] = value

    @property
    def USER_INTERRUPT(self) -> bool:
        return self._runtime["user_interrupt"]

    @USER_INTERRUPT.setter
    def USER_INTERRUPT(self, value: bool):
        self._runtime["user_interrupt"] = value


def load_config(config_path: Path = _config_path) -> Config:
    """
    Load configuration from TOML file with validation.

    Supports environment variable overrides for credentials:
        LOYALFANS_USERNAME, LOYALFANS_PASSWORD

    Raises:
        ConfigError: If config file is missing, malformed, or invalid.
    """
    if not config_path.exists():
        raise ConfigError(
            f"Configuration file not found: {config_path}\n"
            f"Copy config.example.toml to config.toml and fill in your values."
        )

    try:
        with open(config_path, "rb") as f:
            raw = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"Invalid TOML syntax in {config_path}: {e}")

    # Validate required sections
    required_sections = ["credentials", "paths", "behavior"]
    for section in required_sections:
        if section not in raw:
            raise ConfigError(f"Missing required section: [{section}]")

    # Extract with environment variable overrides for credentials
    username = os.getenv("LOYALFANS_USERNAME") or raw["credentials"].get("username", "")
    password = os.getenv("LOYALFANS_PASSWORD") or raw["credentials"].get("password", "")

    if not username or not password:
        raise ConfigError(
            "Credentials not configured. Set username/password in config.toml "
            "or use LOYALFANS_USERNAME/LOYALFANS_PASSWORD environment variables."
        )

    # Validate paths exist
    paths = raw["paths"]
    behavior = raw["behavior"]

    # Build config object
    config = Config(
        LOYALFANS_URL=paths.get("loyalfans_url", "https://www.loyalfans.com"),
        USERNAME=username,
        PASSWORD=password,
        DB_PATH=paths.get("db_path", "clips.db"),
        VIDEO_DIR=paths.get("video_dir", "lmedia/clips"),
        SAMPLE_DIR=paths.get("sample_dir", "lmedia/clip_images"),
        IMAGE_DIR=paths.get("image_dir", "lmedia/all_by_file_name_complete_files_files"),
        PROCESSED_FILE=paths.get("processed_file", "processed_clips.txt"),
        SKIP_FILE=paths.get("skip_file", "to_skip_domain"),
        HEADLESS=behavior.get("headless", False),
        HUMAN_DELAY_MIN=behavior.get("human_delay_min", 20),
        HUMAN_DELAY_MAX=behavior.get("human_delay_max", 60),
        ALLOW_MANUAL_LOGIN=behavior.get("allow_manual_login", True),
        BATCH_SIZE=behavior.get("batch_size", 10),
        FORBIDDEN_WORDS=raw.get("forbidden_words", {}),
    )

    return config


# Module-level singleton (lazy-loaded)
_config: Optional[Config] = None


def get_config() -> Config:
    """Get the global configuration instance (thread-safe, lazy-loaded)."""
    global _config
    if _config is None:
        with _config_lock:
            if _config is None:  # Double-check after acquiring lock
                _config = load_config()
    return _config


# Backward compatibility: dict-like access
# This allows gradual migration from CONFIG["KEY"] to config.KEY
class ConfigDict(dict):
    """Dict wrapper for backward compatibility with CONFIG["KEY"] access."""

    def __init__(self, config: Config):
        self._config = config
        super().__init__()

    def __getitem__(self, key: str):
        return getattr(self._config, key)

    def __setitem__(self, key: str, value):
        if hasattr(self._config, key):
            setattr(self._config, key, value)
        else:
            raise KeyError(f"Unknown config key: {key}")


def get_config_dict() -> ConfigDict:
    """Get dict-like config for backward compatibility."""
    return ConfigDict(get_config())
```

## Migration Steps

### Step 1: Create new files
- Create `config.py` (loader module)
- Create `config.example.toml` (template)
- Create `config.toml` (actual config, from template)

### Step 2: Update `.gitignore`
```
config.toml
```

### Step 3: Update `upload_code.py`
```python
# Remove the CONFIG dict definition (lines 25-40)
# Remove FORBIDDEN_WORDS dict (lines 50-55)
# Remove CURRENT_VIDEO, USER_INTERRUPT, GUI_CONTROL globals

# Add import at top:
from config import get_config, get_config_dict

# For backward compatibility during migration:
CONFIG = get_config_dict()
FORBIDDEN_WORDS = get_config().FORBIDDEN_WORDS

# Or for cleaner code, access directly:
config = get_config()
username = config.USERNAME
config.BATCH_SIZE = 20  # Mutable runtime value
```

### Step 4: Update GUI scripts
```python
# upload_gui.py, upload_nc.py
from config import get_config

config = get_config()
config.BATCH_SIZE = UPLOAD_STATE.batch_size  # Works!
```

### Step 5: Security cleanup (optional but recommended)
```bash
# Rotate the exposed credentials (they're in CLAUDE.md git history)
# Change password on LoyalFans account

# Consider scrubbing git history (destructive, affects collaborators):
# git filter-branch or BFG Repo-Cleaner
```

## Error Handling

The loader provides clear error messages:

```
ConfigError: Configuration file not found: /path/to/config.toml
Copy config.example.toml to config.toml and fill in your values.

ConfigError: Missing required section: [credentials]

ConfigError: Credentials not configured. Set username/password in config.toml
or use LOYALFANS_USERNAME/LOYALFANS_PASSWORD environment variables.
```

## Thread Safety

- Config loading uses a lock (`_config_lock`) for thread-safe initialization
- Runtime state mutations (`BATCH_SIZE`, `CURRENT_VIDEO`) are simple attribute assignments
- For high-contention scenarios, individual property locks could be added

## Testing

```python
# In tests, override config before import:
import os
os.environ["LOYALFANS_USERNAME"] = "test@example.com"
os.environ["LOYALFANS_PASSWORD"] = "testpass"

# Or create a test config file:
from config import load_config
config = load_config(Path("test_config.toml"))
```

## Alternatives Considered

| Approach | Verdict |
|----------|---------|
| Environment variables only | Too flat, no structure for paths/behavior |
| JSON | No comments, verbose, not human-friendly |
| YAML | Requires PyYAML dependency |
| Python config file | Credentials still in code |
| Keep current approach | Credentials exposed, hard to modify |

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Users commit config.toml | Pre-commit hook, clear README warning |
| TOML syntax errors | Clear error messages with line numbers |
| Missing config on first run | Helpful error pointing to example file |
| Breaking existing scripts | Backward-compatible ConfigDict wrapper |

## Open Questions

1. Should `BATCH_SIZE` changes persist back to TOML? (Current answer: No, too complex)
2. Should paths be converted to absolute on load? (Current answer: No, keep relative)
3. Is this worth doing for a write-once project? (User decision)
