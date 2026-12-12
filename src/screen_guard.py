"""
Screen guard: get the game to the normal game view (the world, HUD showing, nothing open) from WHATEVER it is
showing, before the bot does something that needs the world - the Scrap Bot, the emote scan, saying an emote - and
whenever the event bot meets a screen it doesn't recognise.

    guard.settle("the emote scan", allow=())      -> True: in the world, nothing open
    guard.settle("the Scrap Bot", allow=("scrap_menu",))   (the scrap menu open is fine: that's where we're going)

How it works: look, name what is on screen, do the ONE thing that screen needs, look again - until the world shows
(twice in a row). It reuses everything the event bot already knows about the game's screens (title screen, play
select, loading screens, World Full, respawn, Pay Caps prompts, message boxes, workbench menus, the social menu,
the map, the weapon / emote wheels ...), so a bot started on ANY of them finds its own way out:

    loading screen / World Full ......... wait it out (never press anything; the wait can take minutes)
    title screen / play select .......... PLAY > ADVENTURE, then the loading screen after it
    Pay Caps to travel prompt ........... No (never Yes, never Esc / Tab / M)
    respawn, "OK" boxes, known boxes .... their own handlers
    workbench / scrap menu, social menu,
    weapon wheel, emote wheel, map ...... closed the way each one closes
    something nobody taught it .......... first the MAP TEST: press M. If the map opens, that screen WAS the game
                                          view (a HUD the bot can't read: vanilla HUD, another HUD colour, no HUD
                                          mod), so the map is closed again and the guard is done. Only if M opens
                                          nothing: Esc, Tab ... one key at a time, looking after each one, never Enter
                                          / Space / a click; a pause menu that Esc opened is closed by Esc again

Whatever happens, the number of keys it presses for screens it doesn't know is capped (MAX_UNKNOWN_KEYS), so it can
never loop (it used to: Tab in the game view opened the Pip-Boy on its MAP tab, the map was closed, the game view was
still not recognised, Tab again ... for ever). A map or pause menu that opens right after one of its own keys proves
the screen before it was the game view, and so does a known screen it keeps coming back to.

It never raises and never hangs: it returns False after `timeout` seconds (a loading screen that is still loading
extends the time) and the caller carries on / reports it.

The recognising and the pressing live in an `env` object (see TmEnv), so the logic can run against a simulated
game.
"""
import time
import paths
import game
import screen_text
import map_screen
import social_menu

# what a screen can be called (env.classify returns one of these)
WORLD = "world"                # the normal game view
UNKNOWN = "unknown"
# screens that are waited out (nothing is pressed), they extend the deadline while they last
WAITS = ("loading", "limbo")
# every other known screen has a handler in env.handle(name)

# the escape ladder for a screen nobody taught the bot: one key at a time, a look after each. Never Enter / Space.
LADDER = ("esc", "tab", "esc", "tab", "esc", "esc")   # Esc first: Tab in the game view opens the Pip-Boy
LADDER_ROUNDS = 2              # the ladder is walked this many times before giving up
UNKNOWN_LOOKS = 3              # unknown this many looks in a row before the first key (fades, tool tips, a slow redraw)
# Seconds between looks at an unknown screen.
LOOK_GAP = 1.0
# Seconds a key gets to change the screen.
KEY_WAIT = 1.4
STABLE_LOOKS = 2               # the world must show this many looks in a row
# Seconds before settle() gives up.
DEFAULT_TIMEOUT = 20 * 60
LOAD_EXTEND = 180              # a loading screen on screen = at least this much time left
MAP_TEST_KEY = "m"             # opens the map from the game view (and only from there)
MAP_TESTS = 2                  # map tests per settle (a slow map can miss the first look)
MAX_UNKNOWN_KEYS = len(LADDER) * LADDER_ROUNDS + MAP_TESTS   # hard cap on keys pressed for unknown screens
PROOF_WINDOW = 8.0             # seconds after one of OUR keys in which a map / pause menu proves "that was the world"
PROVEN_BY = ("map", "pause")   # screens that M / Esc / Tab only open from the game view
SAME_SCREEN_MAX = 4            # a known screen handled this often in a row: its handler isn't closing it, use keys

# words that only the normal game view's HUD shows (bottom bar: "LVL: 733 XP: ...", the stimpak line, the clock)
HUD_WORDS = ("lvl", "xp:", "stimpaks", "superstimpaks", "treasury", "local:", "score:", "rank:", "radio")


def hud_words(words):
    """True if the OCR words of a screen contain the bottom-bar HUD text (the normal game view)."""
    hits = 0
    for w in words or []:
        w = str(w).lower()
        if any(w.startswith(h) for h in HUD_WORDS):
            hits += 1
    return hits >= 1


# Words of the pause menu.
PAUSE_WORDS = ("settings", "controls", "resume", "photo")


def pause_menu_words(words):
    """The pause menu (Esc in the world): 'SETTINGS', 'CONTROLS', 'RESUME' ... plus exit text."""
    t = " ".join(str(w).lower() for w in words or [])
    return sum(w in t for w in PAUSE_WORDS) >= 2 or ("exit" in t and "main menu" in t)


class Guard:
    """env: classify() -> name, handle(name) -> None, key(name), sleep(s), now() -> float, log(msg), shot(label)."""

    def __init__(self, env):
        """Keep the env every look and key goes through."""
        self.env = env

    def settle(self, purpose, allow=(), timeout=DEFAULT_TIMEOUT):
        """Get to the normal game view (or to a screen in `allow`). True when there, False if it never got there."""
        env = self.env
        start = env.now()
        deadline = start + timeout
        stable = 0
        unknown_looks = 0
        rung = 0
        last = None
        said = None
        keys_used = 0          # keys pressed for unknown screens, all told (never reset: the loop guard)
        map_tests = 0
        last_key_at = None     # when we last pressed a key FROM an unknown screen
        proven = False         # an unknown screen was shown to be the game view (its HUD just isn't readable)
        same_count = 0
        while env.now() < deadline:
            name = env.classify()
            if name == UNKNOWN and proven:
                name = WORLD                      # the screen the map test / Esc proved is the game view
            if name == WORLD or name in allow:
                stable += 1
                unknown_looks = 0
                if stable >= STABLE_LOOKS:
                    if said or proven:
                        env.log(f"Screen guard: ready for {purpose} (took {int(env.now() - start)} s).")
                    return True
                env.sleep(0.4)
                continue
            stable = 0
            # A map / pause menu right after one of our keys on an unknown screen: that screen was the game view.
            if (name in PROVEN_BY and last_key_at is not None and env.now() - last_key_at <= PROOF_WINDOW
                    and not proven):
                proven = True
                env.log(f"Screen guard ({purpose}): the {name} opened from that screen, so it was the game view "
                        "(a HUD I can't read). Closing the " + name + ".")
            if name != said:
                if name != UNKNOWN:
                    env.log(f"Screen guard ({purpose}): on the {name.replace('_', ' ')}.")
                said = said if name == UNKNOWN else name
            if name == last and name != UNKNOWN and name not in WAITS:
                same_count += 1
            else:
                same_count = 0
            if name != last and name != UNKNOWN:
                rung = 0                          # a screen we know: the ladder starts over if it ever comes to that
            last = name
            if name in WAITS:
                deadline = max(deadline, env.now() + LOAD_EXTEND)
                unknown_looks = 0
                env.handle(name)
                continue
            if name != UNKNOWN and same_count < SAME_SCREEN_MAX:
                unknown_looks = 0
                env.handle(name)
                continue
            if name != UNKNOWN:
                env.log(f"Screen guard ({purpose}): the {name.replace('_', ' ')} doesn't close. Trying keys.")
            else:
                # nobody taught the bot this screen
                unknown_looks += 1
                if unknown_looks < UNKNOWN_LOOKS:
                    env.sleep(LOOK_GAP)
                    continue
            if keys_used >= MAX_UNKNOWN_KEYS:
                env.log(f"Screen guard ({purpose}): a screen that M / Tab / Esc don't get out of. Carrying on anyway.")
                env.shot("unknown_screen_guard")
                return False
            keys_used += 1
            if name == UNKNOWN and map_tests < MAP_TESTS:
                map_tests += 1
                env.log(f"Screen guard ({purpose}): unknown screen. Map test: M ({map_tests}/{MAP_TESTS}). If the "
                        "map opens, this is the game view.")
                key = MAP_TEST_KEY
            else:
                key = LADDER[rung % len(LADDER)]
                rung += 1
                env.log(f"Screen guard ({purpose}): unknown screen. Trying {key.upper()} ({keys_used}/"
                        f"{MAX_UNKNOWN_KEYS}), then looking again.")
            env.key(key)
            last_key_at = env.now()
            unknown_looks = UNKNOWN_LOOKS - 1     # after a key: one look is enough before the next decision
            env.sleep(KEY_WAIT)
        env.log(f"Screen guard ({purpose}): still not in the world after {int(timeout // 60)} minutes. Carrying on.")
        env.shot("screen_guard_timeout")
        return False


# ---------------------------------------------------------------- the real game (testmain)
class TmEnv:
    """Recognisers + handlers taken from testmain: the same ones the event bot's step() uses."""

    def __init__(self, tm, allow=()):
        """tm = the testmain module; allow = screens settle() may stop on."""
        self.tm = tm
        self.allow = tuple(allow)
        self._words = None

    # -- time
    now = staticmethod(time.time)
    sleep = staticmethod(time.sleep)

    def log(self, msg):
        """Log a line."""
        game.logger.info(msg)

    def key(self, name):
        """Tap a key."""
        game.inputs.press(name, 0.1)

    def shot(self, label):
        """Save a screenshot in debug/ with a name that says why."""
        tm = self.tm
        try:
            import os
            os.makedirs(paths.state("debug"), exist_ok=True)
            tm.game_io.screenshot().save(os.path.join(paths.state("debug"), time.strftime(f"{label}_%Y%m%d_%H%M%S.png")))
        except Exception:
            pass

    # -- what is on screen? In the order that matters: a Pay Caps prompt before anything that presses Enter
    def classify(self):
        """Name the screen: WORLD, UNKNOWN, one of WAITS or a name handle() knows. A screen that can't be read is
        UNKNOWN.
        """
        tm = self.tm
        try:
            if not game.switch_to_application(open_if_not_found=False):
                return "unreachable"
            if map_screen.caps_prompt_visible():
                return "caps"
            game.invalidate_frame()
            words = tm.read_screen_words()
            self._words = words
            if screen_text.is_caps_prompt_text(words):
                return "caps"
            if game.find_icon_positions(tm.OK_ICON):
                return "ok_popup"
            if map_screen.tab_continue_visible():
                return "tab_continue"
            if game.find_any(social_menu.MENU_ICONS) or social_menu.main_menu_visible(words):
                return "main_menu"
            if tm.mv.play_select_words_hint(words) and social_menu.play_select_visible():
                return "play_select"
            if tm.loading_now(words):
                return "loading"
            if screen_text.in_limbo(words):
                return "limbo"
            if screen_text.is_select_respawn_location(words) or screen_text.is_respawn_state(words):
                return "respawn"
            wb = map_screen.workbench_menu(words)
            if wb == "scrap menu" and "scrap_menu" in self.allow:
                return "scrap_menu"
            if wb:
                return "workbench"
            if tm.sv.popup_box(tm.sv.to_frame(game.grab_frame())) is not None:
                return "dialog"
            if screen_text.is_too_close_text(" ".join(words)):
                return "too_close"
            if screen_text.weapon_wheel_text(words):
                return "weapon_wheel"
            if screen_text.challenges_screen_text(words):
                return "challenges"               # Tab) BACK; its HUD-like "RANK: 218/100" must not pass as the world
            if social_menu.find_friend_tab():
                return "friends_menu"
            if self._emote_wheel_open():
                return "emote_wheel"
            if self._seasons_open():
                return "seasons"                  # M there USES a booster: it is closed with Tab, never tested with M
            if map_screen.camp_label_found() or tm.map_state()[0] == "open" or screen_text.camp_slots_text(words):
                return "map" if "map" not in self.allow else WORLD
            if pause_menu_words(words):
                return "pause"
            if hud_words(words):
                return WORLD
            return UNKNOWN
        except Exception:
            game.logger.exception("Screen guard: couldn't read the screen:")
            return UNKNOWN

    def _seasons_open(self):
        """True if the Seasons screen is up."""
        tm = self.tm
        try:
            return bool(tm.score_boost.seasons_screen(tm.sv.to_frame(game.grab_frame())))
        except Exception:
            return False

    def _emote_wheel_open(self):
        """True if the emote wheel is up."""
        tm = self.tm
        try:
            return bool(tm.ew.is_open(tm.sv.to_frame(game.grab_frame())))
        except Exception:
            return False

    # -- one thing for each screen
    def handle(self, name):
        """Do the one thing this screen needs. Takes as long as that takes."""
        tm = self.tm
        words = self._words
        if name == "caps":
            tm.caps_prompt_step(words)          # No - never Yes (see decline_pay_caps)
        elif name == "ok_popup":
            tm.okcheck()
        elif name == "tab_continue":
            tm.tab_continue_step()
        elif name == "main_menu":
            tm.title_screen_join()
        elif name == "play_select":
            tm.play_select_join()
        elif name == "loading":
            tm.loading_just_cleared(True)
            tm.watch_loading(True, words)
            tm.checked_wait(4, "Loading screen")
        elif name == "limbo":
            tm.wait_in_limbo()
        elif name == "respawn":
            tm.respawn_step(words or [])
        elif name == "workbench":
            kind = map_screen.workbench_menu(words) or "workbench menu"
            tm.leave_workbench(kind)
        elif name == "dialog":
            if not map_screen.dialog_step():
                self.key("tab")         # an unknown message box: Tab = cancel / back, never Enter
                time.sleep(1.0)
        elif name == "too_close":
            tm.handle_too_close("screen guard")
        elif name == "weapon_wheel":
            tm.close_weapon_wheel(words)
        elif name == "challenges":
            tm.leave_challenges_screen(words)
        elif name == "friends_menu":
            tm.close_friends_menu()
        elif name == "emote_wheel":
            self.key("tab")
            time.sleep(1.0)
        elif name == "seasons":
            self.key("tab")             # Tab) CANCEL back to the map; the map is closed next
            time.sleep(1.2)
        elif name == "map":
            map_screen.close_map()
        elif name == "pause":
            self.key("esc")
            time.sleep(1.2)
        elif name == "unreachable":
            time.sleep(2.0)
        else:
            time.sleep(1.0)


def settle(tm, purpose, allow=(), timeout=DEFAULT_TIMEOUT):
    """The real thing: see the module docstring. Never raises."""
    try:
        return Guard(TmEnv(tm, allow)).settle(purpose, allow=allow, timeout=timeout)
    except SystemExit:
        raise
    except Exception:
        game.logger.exception("Screen guard crashed:")
        return False
