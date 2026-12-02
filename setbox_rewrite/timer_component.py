from __future__ import annotations

from collections.abc import Callable
from typing import Any

import streamlit as st


_TIMER_HTML = """
<div class="setbox-timer">
  <output class="setbox-timer__display" aria-live="off">00:00.0</output>
  <button class="setbox-timer__button" type="button"></button>
</div>
"""

_TIMER_CSS = """
.setbox-timer {
  display: grid;
  gap: 0.75rem;
  justify-items: center;
  font-family: var(--st-font);
}
.setbox-timer__display {
  color: var(--st-text-color);
  font-size: clamp(2.5rem, 10vw, 5rem);
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  line-height: 1.1;
}
.setbox-timer__button {
  background: var(--st-primary-color);
  border: 0;
  border-radius: var(--st-button-radius);
  color: var(--st-background-color);
  cursor: pointer;
  font: inherit;
  font-size: 1.1rem;
  font-weight: 700;
  min-height: 3.25rem;
  padding: 0.7rem 1.5rem;
  width: 100%;
}
.setbox-timer__button:focus-visible {
  outline: 3px solid var(--st-text-color);
  outline-offset: 3px;
}
.setbox-timer__button:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}
"""

_TIMER_JS = """
export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const root = parentElement.querySelector(".setbox-timer");
  const display = parentElement.querySelector(".setbox-timer__display");
  const button = parentElement.querySelector(".setbox-timer__button");
  if (!root || !display || !button) return;

  const stoppedElapsed = Number(root.dataset.stoppedElapsedSeconds);
  const locallyStopped = data.running && Number.isFinite(stoppedElapsed);
  if (data.started_at_epoch_ms != null) {
    root.dataset.startedAt = String(data.started_at_epoch_ms);
  }
  let running = Boolean(data.running) && !locallyStopped;
  let elapsedBeforeStart = locallyStopped
    ? stoppedElapsed
    : Number(data.elapsed_seconds || 0);
  if (!data.running) {
    delete root.dataset.stoppedElapsedSeconds;
  }
  button.textContent = running ? data.stop_label : data.start_label;
  button.setAttribute("aria-label", button.textContent);
  button.disabled = Boolean(data.disabled) || locallyStopped;

  if (root.__timerFrame) {
    cancelAnimationFrame(root.__timerFrame);
    root.__timerFrame = null;
  }

  const formatTime = (seconds) => {
    const tenths = Math.max(0, Math.round(seconds * 10));
    const minutes = Math.floor(tenths / 600);
    const wholeSeconds = Math.floor((tenths % 600) / 10);
    const tenth = tenths % 10;
    return `${String(minutes).padStart(2, "0")}:${String(wholeSeconds).padStart(2, "0")}.${tenth}`;
  };

  const render = () => {
    if (!running) return;
    const startedAt = Number(root.dataset.startedAt);
    if (!Number.isFinite(startedAt)) return;
    display.textContent = formatTime(
      elapsedBeforeStart + (performance.timeOrigin + performance.now() - startedAt) / 1000
    );
    root.__timerFrame = requestAnimationFrame(render);
  };

  if (running) {
    render();
  } else {
    display.textContent = formatTime(elapsedBeforeStart);
  }

  button.onclick = () => {
    if (button.disabled) return;
    if (running) {
      const startedAt = Number(root.dataset.startedAt);
      const elapsedMs = Math.max(
        0,
        performance.timeOrigin + performance.now() - startedAt + elapsedBeforeStart * 1000
      );
      running = false;
      root.dataset.stoppedElapsedSeconds = String(elapsedMs / 1000);
      if (root.__timerFrame) {
        cancelAnimationFrame(root.__timerFrame);
        root.__timerFrame = null;
      }
      display.textContent = formatTime(elapsedMs / 1000);
      button.textContent = data.start_label;
      button.setAttribute("aria-label", data.start_label);
      setTriggerValue("stopped", elapsedMs);
      return;
    }
    const startedAt = performance.timeOrigin + performance.now();
    delete root.dataset.stoppedElapsedSeconds;
    elapsedBeforeStart = 0;
    root.dataset.startedAt = String(startedAt);
    running = true;
    button.textContent = data.stop_label;
    button.setAttribute("aria-label", data.stop_label);
    setTriggerValue("started", startedAt);
    render();
  };
}
"""

_TIMER_COMPONENT = st.components.v2.component(
    "setbox_live_timer",
    html=_TIMER_HTML,
    css=_TIMER_CSS,
    js=_TIMER_JS,
)


def timer_widget(
    *,
    running: bool,
    elapsed_seconds: float,
    start_label: str,
    stop_label: str,
    disabled: bool = False,
    started_at_epoch_ms: float | None = None,
    key: str = "setbox-timer",
) -> Any:
    noop: Callable[[], None] = lambda: None
    return _TIMER_COMPONENT(
        data={
            "running": running,
            "elapsed_seconds": elapsed_seconds,
            "start_label": start_label,
            "stop_label": stop_label,
            "disabled": disabled,
            "started_at_epoch_ms": started_at_epoch_ms,
        },
        key=key,
        on_started_change=noop,
        on_stopped_change=noop,
    )
