Real game captures for the screen-reading tests (tests/test_replay.py, RealFrames).

Each capture is a 1280x800 PNG of the game window (the bot's debug/ screenshots are; so is a plain screenshot of
the borderless game at the Bot Resolution). List what each one shows in expected.json:

    {
      "map_open_event_list.png": {"map_state": "open", "caps_prompt_visible": false},
      "pay_caps_no_selected.png": {"caps_prompt_visible": true, "map_state": "closed"},
      "scrap_menu.png": {"workbench_menu": "scrap menu"}
    }

Detectors that can be named: map_state (open / weak / closed), caps_prompt_visible (true / false),
workbench_menu ("scrap menu" / "workbench menu" / null), camp_label_found (true / false).
Add a capture whenever the bot misreads a screen: it then stays fixed.
