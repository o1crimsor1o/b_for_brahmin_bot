Start here

This folder is for example screenshots used to check the Bot. Look over a screenshot before sharing it. Crop names, chat, and anything you want to keep private.

Real game captures for the screen-reading tests (tests/test_replay.py, RealFrames).

The quick way: when the bot misreads a screen, press F8 while that screen is up (the Control Panel saves the game
window and what the bot reads on it in captures/ in the state folder), then

    tools/add_capture.py ~/.local/share/brahmin/captures/<time>.png <a name>

copies it here and lists what the bot read in expected.json. Correct the values it got wrong: the test then fails
until the bot reads that screen right, and keeps it right afterwards.

By hand: any 1280x800 PNG of the game window (the bot's debug/ screenshots are; so is a screenshot of the
borderless game at the Bot Resolution), listed in expected.json:

    {
      "map_open_event_list.png": {"map_state": "open", "caps_prompt_visible": false},
      "pay_caps_no_selected.png": {"caps_prompt_visible": true, "map_state": "closed"},
      "scrap_menu.png": {"workbench_menu": "scrap menu"}
    }

Detectors that can be named (src/frame_replay.py, DETECTORS): map_state (open / weak / closed),
caps_prompt_visible (true / false), workbench_menu ("scrap menu" / "workbench menu" / null),
camp_label_found (true / false), head_hunt_on_screen (true / false), social_tab ("friends" /
"team" / "public" / "recent" / null).

The social_tab_*.png frames keep only the social menu's tab bar (the rest is blacked out), so no friend's name is
in the repository. Do the same with any capture that shows other players.
