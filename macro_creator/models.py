"""Core data model: actions, triggers, macros and profiles."""

import os
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class Action:
    type: str
    params: Dict[str, Any] = field(default_factory=dict)

    def summary(self) -> str:
        p = self.params
        if self.type == "mouse_move":
            base = f"Move to ({p.get('x')}, {p.get('y')}) over {p.get('duration', 0.1)}s"
        elif self.type == "mouse_click":
            base = f"Click {p.get('button', 'left')} x{p.get('clicks', 1)} at ({p.get('x')}, {p.get('y')})"
        elif self.type == "mouse_down":
            base = f"Mouse down ({p.get('button', 'left')}) at ({p.get('x')}, {p.get('y')})"
        elif self.type == "mouse_up":
            base = f"Mouse up ({p.get('button', 'left')}) at ({p.get('x')}, {p.get('y')})"
        elif self.type == "key_press":
            base = f"Press key '{p.get('key')}'"
        elif self.type == "key_write":
            txt = p.get("text", "")
            base = f"Type text \"{txt[:25]}{'...' if len(txt) > 25 else ''}\""
        elif self.type == "wait":
            if p.get("random"):
                base = f"Wait random {p.get('random_min', 0.1)}-{p.get('random_max', 1.0)}s"
            else:
                base = f"Wait {p.get('seconds', 1.0)}s"
        else:
            base = f"{self.type}: {p}"
        if p.get("use_macro_image") and self.type in (
            "mouse_click",
            "mouse_move",
            "mouse_down",
            "mouse_up",
        ):
            base += " [on macro image]"
        if p.get("wait_after"):
            base += f" + wait {p.get('wait_after')}s"
        return base


@dataclass
class MacroTrigger:
    mode: str = "image"
    template_path: str = ""
    template_paths: List[str] = field(default_factory=list)
    region: Optional[Tuple[int, int, int, int]] = None
    scan_whole_screen: bool = False
    target_window: str = "Full Monitor"
    # Client-area size of the target window when the macro was authored.
    # Coordinates (region + action x/y) are stored relative to this size.
    window_size: Optional[Tuple[int, int]] = None
    input_method: str = "sendmessage_activate"
    confidence: float = 0.85
    target_text: str = ""
    regex: bool = False
    match_mode: str = "any"
    delay_seconds: float = 1.0
    poll_interval: float = 0.25
    cooldown_seconds: float = 2.0
    loop_enabled: bool = True
    loop_delay: float = 0.5
    action_delay: float = 0.0
    fire_once: bool = False
    max_cycles: int = 0
    stop_after_seconds: float = 0.0

    def all_templates(self) -> List[str]:
        paths: List[str] = []
        if self.template_path:
            paths.append(self.template_path)
        for p in self.template_paths or []:
            if p and p not in paths:
                paths.append(p)
        return paths


@dataclass
class Macro:
    name: str
    trigger: MacroTrigger = field(default_factory=MacroTrigger)
    actions: List[Action] = field(default_factory=list)
    enabled: bool = True
    hotkey: str = ""
    last_run: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "hotkey": self.hotkey,
            "last_run": self.last_run,
            "trigger": asdict(self.trigger),
            "actions": [asdict(a) for a in self.actions],
        }

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "Macro":
        trig_data = data.get("trigger", {}) or {}
        valid_keys = MacroTrigger.__dataclass_fields__.keys()
        filtered_trig = {k: v for k, v in trig_data.items() if k in valid_keys}
        if not filtered_trig.get("mode"):
            filtered_trig["mode"] = "image"
        if not isinstance(filtered_trig.get("template_paths"), list):
            filtered_trig["template_paths"] = []
        trig = MacroTrigger(**filtered_trig)
        if trig.region is not None:
            trig.region = tuple(trig.region)
        if trig.window_size is not None:
            try:
                ws = tuple(int(v) for v in trig.window_size)
                trig.window_size = ws if len(ws) == 2 else None
            except (TypeError, ValueError):
                trig.window_size = None
        acts = [Action(**a) for a in data.get("actions", [])]
        return Macro(
            name=data["name"],
            trigger=trig,
            actions=acts,
            enabled=data.get("enabled", True),
            hotkey=data.get("hotkey", ""),
            last_run=float(data.get("last_run", 0.0) or 0.0),
        )


@dataclass
class Profile:
    """A named collection of macros with its own set of images."""

    name: str
    macros: List[Macro] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "macros": [m.to_dict() for m in self.macros]}

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "Profile":
        return Profile(
            name=data["name"],
            macros=[Macro.from_dict(m) for m in data.get("macros", [])],
        )


def iter_image_paths(macros: List[Macro]) -> List[str]:
    """Return every distinct template image path referenced by *macros*."""
    seen: List[str] = []

    def _add(path: str):
        if path and path not in seen:
            seen.append(path)

    for macro in macros:
        for path in macro.trigger.all_templates():
            _add(path)
        for action in macro.actions:
            scan = action.params.get("scan_image")
            if scan:
                _add(scan)
    return seen
