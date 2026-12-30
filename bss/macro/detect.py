"""Answers the macro's screen questions ("is the cannon prompt up?", "how full is the bag?").

Detect wraps a vision Profile and a frame source (a function returning the latest Frame). The
macro calls detect(name) for yes/no questions and detect.value(name) for numbers. Both return None
when the answer can't be told: the detector is uncalibrated, the screen check failed, or there is no
frame. Route steps treat None as "can't tell", so the macro degrades to open-loop instead of crashing.

"in_field" is worked out over time rather than from one screenshot: you are in a field when the
backpack is filling. The first call of a burst records the bag level; later calls in the burst say
True once it has risen.

SimDetect gives scripted answers for dry runs and tests, driven by the macro's own state (where the
player is supposed to be), so the whole loop can run without the game.
"""

FRAME_MAX_AGE = 0.05  # reuse a screenshot for this long (seconds)
IN_FIELD_RISE = 0.5   # bag must rise this many percent to count as "in a field"
IN_FIELD_GAP = 2.0    # calls further apart than this start a new burst
PERCENT = ("backpack_pct",)  # detectors whose 0..1 answer is reported as a percentage


def in_tent(frame):
    """Whether it stands in the Ticket Shop's tent, camera facing away from the hives: its right wall fills that side of
    the picture. (2026-12-30: 0.93 to 1 of the points red in 24 pictures from all over the tent but its doorway; of some
    1,860 from elsewhere one had more than 0.87, right against the red cannon.)"""
    points = [frame.pixel(int(frame.width * (0.80 + 0.01 * i)), int(frame.height * (0.16 + 0.02 * k)))
              for i in range(13) for k in range(10)]
    return sum(r >= 90 and g * 4 <= r and b * 4 <= r for r, g, b in points) >= 0.9 * len(points)


class Detect:
    def __init__(self, profile, frame_source, clock, ocr=None, allow_uncalibrated=False):
        self.profile = profile
        self.frame_source = frame_source
        self.clock = clock
        self.ocr = ocr
        self.allow_uncalibrated = allow_uncalibrated
        self._frame, self._frame_t, self._prev = None, -1.0, None
        self._burst = None  # (last call time, baseline bag %)
        self._view_hive = False  # see own_hive_up

    def forget(self):
        """After a pause: by the run's clock the last picture is still a new one."""
        self._frame = self._prev = None

    def frame(self):
        now = self.clock.now()
        if self._frame is None or now - self._frame_t > FRAME_MAX_AGE:
            self._prev, self._frame, self._frame_t = self._frame, self.frame_source(), now
        return self._frame

    def value(self, name):
        if name == "in_field":
            return self._in_field()
        if name == "in_tent":
            frame = self.frame()
            return None if frame is None else in_tent(frame)
        det = self.profile.detectors.get(name)
        if det is None or (not det.calibrated and not self.allow_uncalibrated):
            return None
        frame = self.frame()
        if frame is None:
            return None
        if name in ("hive_prompt", "hive_banner", "hive_converting"):
            from bss.macro.rejoin import make_honey
            if make_honey(frame):
                return name == "hive_prompt"
        result = self.profile.run(name, frame, ocr=self.ocr, prev=self._prev)
        if not result.ok:
            return None
        if name in PERCENT and isinstance(result.value, (int, float)) and not isinstance(result.value, bool):
            return round(result.value * 100, 2)  # bar_fill gives 0..1; tasks work in percent
        return result.value

    def __call__(self, name):
        v = self.value(name)
        return v if v is None or isinstance(v, bool) else bool(v)

    def prompt_up(self):
        """Whether any prompt with the E key is on the screen, whatever it says: by its colours, in a twentieth of a
        second. Reading one takes several times that, and more on a busy computer."""
        from bss.macro.rejoin import prompt_signs
        self._frame = None
        frame = self.frame()
        return frame is not None and prompt_signs(frame)[1]

    def own_hive_up(self):
        """Whether the own hive's prompt or banner is on the screen, as fast as prompt_up. "sure": beside it stands the R
        key for "View Hive", which no other hive's has (2026-12-27: in 86 pictures at the own hive, in none of 376 others
        and of 7 with "Send Trade Request"). The game didn't always show it (not on 2026-12-24): until it was seen once
        in this run any prompt counts (True), and what it says has to be read."""
        from bss.macro.rejoin import prompt_signs, view_hive_key
        self._frame = None
        frame = self.frame()
        if frame is None:
            return False
        if view_hive_key(frame):
            self._view_hive = True
            return "sure"
        return not self._view_hive and prompt_signs(frame)[1]

    def _in_field(self):
        pct = self.value("backpack_pct")
        if pct is None:
            return None
        now = self.clock.now()
        if self._burst is None or now - self._burst[0] > IN_FIELD_GAP:
            self._burst = (now, pct)
            return False
        self._burst = (now, self._burst[1])
        return pct - self._burst[1] >= IN_FIELD_RISE


class SimDetect:
    """Scripted answers for dry runs: reads ctx.state["where"] ("hive", "ramp", "field", ...).

    The bag fills at fill_pct_s while where == "field" and empties at convert_pct_s while
    state["converting"] is set. Prompts are "seen" after a few polls, like strafing up to them.
    balloon_pct_s: a balloon over the hive fills too, and empties after the bag (None: nothing is said about one).
    """

    def __init__(self, ctx, fill_pct_s=1.0, convert_pct_s=4.0, polls_to_see=3, balloon_pct_s=None):
        self.ctx = ctx
        self.fill, self.drain, self.polls_to_see = fill_pct_s, convert_pct_s, polls_to_see
        self.bag = self.balloon = 0.0
        self.balloon_fill = balloon_pct_s
        self._t = ctx.controller.clock.now()
        self._polls, self._seen = {}, {}
        self.calls = []

    def _update(self):
        now = self.ctx.controller.clock.now()
        dt, self._t = now - self._t, now
        state = self.ctx.state
        if state.get("converting"):
            left = self.drain * dt - self.bag
            self.bag = max(0.0, -left)
            self.balloon = max(0.0, self.balloon - max(0.0, left))
        elif state.get("where") in ("arriving", "field"):
            self.bag = min(100.0, self.bag + self.fill * dt)
            self.balloon += (self.balloon_fill or 0.0) * dt

    def value(self, name):
        self._update()
        self.calls.append(name)
        if name == "backpack_pct":
            return round(self.bag, 2)
        if self.balloon_fill is not None and name in ("hive_banner", "hive_converting") \
                and self.ctx.state.get("where") == "hive":
            something = self.bag > 0 or self.balloon > 0
            return bool(self.ctx.state.get("converting")) and something if name == "hive_converting" else not something
        if name == "hive_prompt" and self.ctx.state.get("where") == "hive" and not self.ctx.state.get("walking_in"):
            return True  # standing on the pad
        if name in ("cannon_prompt", "hive_prompt"):  # seen after a few polls, then stays up for a second
            now = self.ctx.controller.clock.now()
            seen = self._seen.get(name)
            if seen is not None and now - seen < 1.0:
                return True
            n = self._polls[name] = self._polls.get(name, 0) + 1
            if n >= self.polls_to_see:
                self._polls[name], self._seen[name] = 0, now
                return True
            return False
        if name == "in_field":
            return self.ctx.state.get("where") in ("arriving", "field")
        if name == "health_empty":
            return True
        if name == "disconnected":
            return False
        return None

    def __call__(self, name):
        v = self.value(name)
        return v if v is None or isinstance(v, bool) else bool(v)
