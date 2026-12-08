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
            return f"Move to ({p.get('x')}, {p.get('y')}) over {p.get('duration', 0.1)}s"
        if self.type == "mouse_click":
            return f"Click {p.get('button', 'left')} x{p.get('clicks', 1)} at ({p.get('x')}, {p.get('y')})"
        if self.type == "mouse_down":
            return f"Mouse down ({p.get('button', 'left')}) at ({p.get('x')}, {p.get('y')})"
        if self.type == "mouse_up":
            return f"Mouse up ({p.get('button', 'left')}) at ({p.get('x')}, {p.get('y')})"
        if self.type == "key_press":
            return f"Press key '{p.get('key')}'"
        if self.type == "key_write":
            txt = p.get("text", "")
            return f"Type text \"{txt[:25]}{'...' if len(txt) > 25 else ''}\""
        if self.type == "wait":
            return f"Wait {p.get('seconds', 1.0)}s"
        if p.get("scan_image"):
            img_name = os.path.basename(p["scan_image"])
            if self.type == "mouse_click":
                return f"Click {p.get('button', 'left')} x{p.get('clicks', 1)} on image '{img_name}'"
            if self.type == "mouse_move":
                return f"Move to image '{img_name}'"
            if self.type == "mouse_down":
                return f"Mouse down ({p.get('button', 'left')}) on image '{img_name}'"
            if self.type == "mouse_up":
                return f"Mouse up ({p.get('button', 'left')}) on image '{img_name}'"
        return f"{self.type}: {p}"


@dataclass
class MacroTrigger:
    mode: str
    template_path: str = ""
    region: Optional[Tuple[int, int, int, int]] = None
    scan_whole_screen: bool = False
    target_window: str = "Full Monitor"
    input_method: str = "sendmessage_activate"
    confidence: float = 0.85
    target_text: str = ""
    delay_seconds: float = 1.0
    poll_interval: float = 0.25
    cooldown_seconds: float = 2.0
    loop_enabled: bool = True
    loop_delay: float = 0.5


@dataclass
class Macro:
    name: str
    trigger: MacroTrigger
    actions: List[Action] = field(default_factory=list)
    enabled: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "trigger": asdict(self.trigger),
            "actions": [asdict(a) for a in self.actions],
        }

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "Macro":
        trig_data = data.get("trigger", {})
        valid_keys = MacroTrigger.__dataclass_fields__.keys()
        filtered_trig = {k: v for k, v in trig_data.items() if k in valid_keys}
        trig = MacroTrigger(**filtered_trig)
        if trig.region is not None:
            trig.region = tuple(trig.region)
        acts = [Action(**a) for a in data.get("actions", [])]
        return Macro(
            name=data["name"],
            trigger=trig,
            actions=acts,
            enabled=data.get("enabled", True),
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
    for macro in macros:
        path = macro.trigger.template_path
        if path and path not in seen:
            seen.append(path)
    return seen
