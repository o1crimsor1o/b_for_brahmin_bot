"""OCR on the game window: a small region, the whole screen's yellow text, a block, the World Activity panel and the lines
of the event list. Also where the tesseract path is set, once per process (tesseract_path_init).

Regions are in game-window pixels at 1280x800. Text comes back in lower case; a failed OCR is printed to the console and
reads as no text.
"""
import pytesseract
import paths
import desktop
from PIL import Image
from press import InputSimulator
import game_io
import numpy as np
import cv2 # Import OpenCV

# Kept for modules that send keys through readtext.
inputs = InputSimulator()

def tesseract_path_init(input_path):
    """Point every OCR call in this process (readtext and all the *_vision modules) at this tesseract binary.
    Empty = leave pytesseract's default ('tesseract' on PATH)."""
    if input_path:
        pytesseract.pytesseract.tesseract_cmd = input_path

def switch_to_application(window_title):
    """Ask for the window with this title to be in front. False if there is none."""
    try:
        hwnd = desktop.find_window([window_title])
        if hwnd == 0:
            print(f"Window '{window_title}' not found")
            return False
        desktop.activate(hwnd)
        return True
    except Exception as e:
        print(f"Error occurred while switching to window: {e}")
        return False

def screenshot():
    """The game window as an image, or None when there is no game window. Asks for it to be in front first."""
    # Take a screenshot of the window
    if switch_to_application("Fallout76"):
        return game_io.screenshot(region=(0, 0, 1280, 800))
    return None


def read_region_text(left, top, width, height, as_list=False, accept=None, psm=7, save_as=None):
    """
    OCR one small region of the game window (e.g. the selected list row).
    Selected rows are dark text on a yellow highlight, so this tries both polarities
    and returns both readings joined, lowercased.
    """

    shot = screenshot()
    if shot is None:
        return ""
    frame = np.array(shot)  # RGB
    h, w = frame.shape[:2]
    left, top = max(0, int(left)), max(0, int(top))
    crop = frame[top:min(h, top + int(height)), left:min(w, left + int(width))]
    if crop.size == 0:
        return ""

    if save_as:  # debug: keep the crop that was OCR'd (overwritten each time) to check the geometry by eye
        try:
            import os
            os.makedirs(paths.state("debug"), exist_ok=True)
            Image.fromarray(crop).save(os.path.join(paths.state("debug"), f"{save_as}.png"))
        except Exception:
            pass

    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    gray = cv2.resize(gray, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    readings = []
    for img in (binary, cv2.bitwise_not(binary)):
        try:
            readings.append(str(pytesseract.image_to_string(
                img, lang="eng", config=f'--oem 3 --psm {int(psm)}')).strip())
            if accept is not None and accept(readings[-1].lower()):
                break   # first polarity already gave a usable reading: skip the second OCR
        except Exception as e:
            print(f"Error during region OCR: {e}")
    readings = [r.lower() for r in readings]
    return readings if as_list else " ".join(readings)


def read_words_fast(shot=None):
    """
    One screenshot + ONE OCR pass over the union of both yellow ranges (readui vers 0 and vers 1 cover
    B 0-100 and B 100-203; this is B 0-203). Replaces readui(False, 1) + readui(False, 0), which took two
    screenshots and ran Tesseract twice. Does not re-focus the window (the bot's step() already did).
    """
    if shot is None:  # a frame captured earlier can be passed in (OCR it while the screen moves on)
        shot = game_io.screenshot(region=(0, 0, 1280, 800))
    frame = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2BGR)
    mask = cv2.inRange(frame, np.array([0, 130, 130]), np.array([203, 255, 255]))
    # Tesseract time grows with image area: OCR only the box around the yellow pixels (same pixels, less blank).
    pts = cv2.findNonZero(mask)
    if pts is None:
        return ""
    x, y, w, h = cv2.boundingRect(pts)
    pad = 10
    mask = cv2.copyMakeBorder(mask[y:y + h, x:x + w], pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
    try:
        return str(pytesseract.image_to_string(mask, lang="eng", config=r'--oem 3 --psm 6')).lower()
    except Exception as e:
        print(f"Error during OCR: {e}")
        return ""


def read_block_text(left, top, width, height):
    """OCR a multi-line block (psm 6) of the game window, both polarities, lowercased and joined."""
    shot = game_io.screenshot(region=(int(left), int(top), int(width), int(height)))
    gray = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2GRAY)
    gray = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    out = []
    for img in (binary, cv2.bitwise_not(binary)):
        try:
            out.append(str(pytesseract.image_to_string(img, lang="eng", config=r'--oem 3 --psm 6')).lower())
        except Exception as e:
            print(f"Error during block OCR: {e}")
    return " ".join(out)


# The World Activity panel (bottom-left of the open map): one row per type, each a big label ("Public Event") with the
# real event name in SMALL text under it ("Bounty Hunting: Head Hunt"). The small text is too small for the full-screen
# OCR to resolve (it needs ~3x), so the panel is read on its own, upscaled.
WORLD_ACTIVITY_REGION = (30, 585, 215, 118)   # left, top, width, height in the 1280x800 window


def read_world_activity(shot=None):
    """OCR the World Activity panel at 3x. Returns lowercased text, e.g. 'public event 1s ago\nbounty hunting: head hunt'."""
    left, top, width, height = WORLD_ACTIVITY_REGION
    if shot is None:
        shot = game_io.screenshot(region=(left, top, width, height))
    else:
        shot = shot.crop((left, top, left + width, top + height))
    gray = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2GRAY)
    gray = cv2.resize(gray, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    text = ""
    for img in (binary, cv2.bitwise_not(binary)):   # normally the first reads it; the second only if it came back empty
        try:
            text = str(pytesseract.image_to_string(img, lang="eng", config=r'--oem 3 --psm 6')).lower()
        except Exception as e:
            print(f"Error during World Activity OCR: {e}")
            text = ""
        if len(text.strip()) >= 12:
            break
    return text


def read_text_lines(left, top, width, height, scale=3):
    """
    OCR a region into text LINES with their height on screen: [(y_centre, text)], lowercased, both polarities
    (light text on dark rows, and the dark text of a selected yellow row). One screenshot, two OCR passes.
    Used to read the whole open event list at once and tell which row each line belongs to.
    """
    shot = game_io.screenshot(region=(int(left), int(top), int(width), int(height)))
    gray = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2GRAY)
    gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    out = []
    for img in (binary, cv2.bitwise_not(binary)):
        try:
            d = pytesseract.image_to_data(img, lang="eng", config=r'--oem 3 --psm 6',
                                          output_type=pytesseract.Output.DICT)
        except Exception as e:
            print(f"Error during line OCR: {e}")
            continue
        lines = {}
        for i, word in enumerate(d["text"]):
            if not str(word).strip():
                continue
            key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
            t, h = d["top"][i], d["height"][i]
            ln = lines.setdefault(key, {"words": [], "top": t, "bottom": t + h})
            ln["words"].append(str(word))
            ln["top"], ln["bottom"] = min(ln["top"], t), max(ln["bottom"], t + h)
        for ln in lines.values():
            y = top + (ln["top"] + ln["bottom"]) / 2 / scale
            out.append((y, " ".join(ln["words"]).lower()))
    return sorted(out)
