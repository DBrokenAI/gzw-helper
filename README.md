# Gray Zone helper

Watches the Gray Zone Warfare window and shows where to go next on the second monitor.
It only looks at the picture on screen. It never reads the game's memory or files, sends input or draws over the game.

## On another computer

Windows 10 or 11, with the game set to English. Any screen size or shape, full screen or in a window: the first time you open a menu in the game, the helper measures it. Nothing else to install.

1. Download `Gray-Zone-helper.exe` from this repository's Releases page and open it
2. Windows may warn that it does not know the app: More info, then Run anyway
3. The first start gets the map and quest data by itself, which takes about a minute

It starts empty and learns that player's progress from their own screen. Its data is in `%LOCALAPPDATA%\GrayZoneHelper\data`; to take progress along, copy `state.json` there while the helper is closed.
From 1.7 on the .exe updates itself: it looks for a new release every minute (a few kilobytes), fetches it, at full speed when the game is closed and at 4 MB a second at most while you play, checks it against GitHub's checksum and swaps it in the next time the helper opens, or at once with Update. Progress stays.

To build the .exe: `.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3`, then `.venv\Scripts\python.exe -m PyInstaller tools/helper.spec --noconfirm`.
To run from source instead: install Python 3.12, then `setup.cmd`. That copy updates with one click too: Update pulls the new version (with git, or as a ZIP when the copy has no `.git`), fetches new parts if it needs any, checks that it loads and opens the helper again. If anything fails, the old version is put back. A copy with changes of your own is left alone.

## Playing together

- **Live positions:** in the Team tab one player presses Start a team and pastes the copied invite to the other, who copies it and presses Join with copied invite. It works from different networks and comes back by itself after a restart
- **Routes:** Share route sends the trip to the team. Each teammate sees it as an offer to preview, accept or decline: yours never changes before you accept. From then on you are on one route: a new order, a stop skipped or added, another landing zone or Undo goes to everyone who accepted, and a bar says what changed. Finishing, another trip and Unload / Regear are only yours. Both need 1.24 for that. Without a team it is copied as a code to paste in a chat, and Load teammate's route opens it
- **Adding to a shared route:** anyone on it can ask to add a quest or a loot place. Everyone gets a card with Yes, No and Show; it is added for all once more than half say yes, and lapses after 3 minutes. Teammates on a version before 1.28 cannot vote and are not counted
- **Door codes:** read a paper in the game and the code is kept with its picture and its door; in doubt you are asked which door. From an earlier raid it is marked as old, because every server has its own
- **Team routes on the map:** routes of quests you both have, routes with some of each of your quests close together, and quests none of you has started. The game only shares a quest that nobody has accepted yet (Accept And Share), so the Team tab lists those under Take together
- **One trip for all of you:** in the Team tab, a trip that covers quests from each of you, marked by whose they are. Share route sends exactly those stops
- **Both your routes in one:** each helper tells the others which trip its player is on. Join both routes puts them together in a short order (`planner.join`), to take and to send. Green stops are yours, blue ones your teammate's, half and half is both. Both need 1.17 for that
- **Both quest lists:** the Quests box switches between both of you and only yours, and suggested routes are ranked by what each of you has and still needs (`planner.suggest`). Both need 1.18 for that
- **Live teammates:** places go out five times a second with speed and direction, so the dot runs on smoothly between messages. Both need 1.7 for that
- **When a teammate leaves:** pressing Leave team takes their quests, and the stops only they needed, off everyone's map at once. Closing the helper does so after 2 minutes, a silent line after 10, because both may come back. Under Team you can press They left. The order of your route stays
- **Shot at?** (under Area) pick a key, turn to where the shots come from and press it: your team sees a fading wedge on the map, and where two of you cross is the likely area. Only your own key press, the helper never looks for enemies
- **Friendlies on your compass:** the distance the game prints above them puts you and a teammate right, and others of your faction show roughly on the map
- **Your whole squad in one sum:** when one of you opens the map, or sees another on the compass, everyone is put right, also someone without a position yet. Needs the same version for everyone in the team
- **Unload / Regear:** goes by the nearest outpost first, then on with your quests
- **Loot runs by key:** with the keys you have, without any, or mixed
- **Short, medium or long:** choose how far you want to walk, for quest trips, loot runs and team routes
- **Your squad on the in-game map:** the green squares are never taken for you, and with a teammate in your squad they give their exact place, on your screen and on theirs
- **One landing zone is enough:** teammates' unlocked landing zones count for your trips too, and it says who orders the helicopter
- **Your route, your way:** every trip is listed at the top of the main screen and drawn on the map. Change route moves, skips or adds stops and picks the landing zones; clicking a stop, quest or landing zone on the map does the same. Your order stays until you change it, and Undo takes a change back
- **Asks about quests close by:** when a quest of yours, of a teammate, or one you could accept lies close to the way ahead (`planner.nearby`), it asks if you want to add it. Nothing joins your trip until you say yes

Your name in the game, positions, the names of your open quests and unlocked landing zones, the trip you are on, shared routes and your answers to them go through a free public message relay (EMQX, with Mosquitto as a spare). They are encrypted with a key that is only in the invite, so the relay sees scrambled data and your internet address. Nothing is sent unless you are in a team.

## A shared screen from Discord

Press Discord screen, open the stream in Discord, press Pop Out on it, then Choose the window. It plays inside the helper; drag it by its title, pull its corner or press Bigger. The picture is only shown, never saved or sent, and the helper never touches your Discord account. Keep the pop-out open (it may be behind other windows, but not minimized); the sound keeps coming from Discord.

## Staying up to date

Once a minute the helper asks GitHub for the number of the newest version and, once a day, whether the public map data comes from a newer game build. New data is fetched and taken into use by itself while you stand still. Bad or incomplete data is put back.

## How it works

- Start: the "Gray Zone helper" desktop shortcut (or `.venv\Scripts\pythonw.exe -m gzwhelper.app`)
- After a game patch: `.venv\Scripts\python.exe -m gzwhelper.build_data` refreshes the task and loot data
- Quest details: fetched once from Zone Intel for the quests you are on, then kept in `data/quests`
- Quest places: every step in order with its own place (`quests.steps`). The area the game itself draws decides; an exact point only counts inside it. Quests without places use their own mark on the in-game map. That mark is only the quest's general place, so it is never shown as a step's exact spot. Places looked up by hand are in `places.py`, and each step says how sure it is: game data and wiki agree, game data only, looked up on the wiki, only an area, or only the quest's mark. `tools/step_list.py` writes every step of every quest to `data/steps.csv`; run it again after a game patch Loot a vendor asks for that lies anywhere shows as "maybe here" and never pulls a trip. Checked against marks read from the in-game map (`tests/test_steps.py`)
- PvP: `gzwhelper/pvp.py` holds player reports; red circles read from your own map are remembered in `data/state.json`
- Trips: made of quests you accepted; ones you could still accept count only where you pass anyway, or as trips of their own after yours; up to two more stops nearby, scored on quests, hideout parts, loot, distance and PvP risk (`planner.py`)
- Your quests from the map: `questmap.py` reads the marks on the in-game map (solid: accepted, black: available) and matches them to each quest's own location, so nobody has to scroll through Tasks. Two looks must agree; a quest is let go after three looks with its place in view and no mark (`State.see_map`)
- Keys and codes: `codes.py` holds the exact places of door codes and quest keys, looked up by hand; shown in each quest, under "Where to get keys and codes" and as marks on the trip map
- Where a code lies away from its door it is a stop on the route, before that door (`codes.along`). It counts as done when you say so, or once a step behind the door is finished, and is asked for again in your next raid because every server has its own code
- After a death (`lobby.killed`, `lobby.respawn`) you are where you respawn, and the page shows where your body is and about how much of its hour is left (`Watcher.fell`). A takeoff is noticed by your view moving, by the air traffic line on your map, or because the menu loses its Vendors and Hideout tabs outside base camp (`screens.at_camp`)
- Does your helicopter go somewhere else than your route, the page asks whether to switch. "Hide route" takes the route off the map and leaves the trip as it is
- Main screen: the map fills the window. On top the next step with Done, for when the helper has not noticed it yet; along the bottom every stop of the trip; at the left a small menu that opens one box at a time (`toDrawer` in `ui.html`). Views are fitted into the part of the map nothing lies on (`free1`)
- What to bring: `bring.py` knows which quest items you already have to carry and which you only get out there. The page lists them with the keys under Bring, to tick off until you leave the raid
- Dev mode: `.venv\Scripts\python.exe tools/dev.py <folder with a copy of data>` opens a second window that reloads while you change the code
- Map: "My quests" shows every quest you accepted by name (a hollow dot: only the region is known); "This trip" puts the numbered stops first and shows only the numbered stops of one trip; "Whole map" and the other tabs show every layer. Every marker stands on a real spot, never an average
- Following you: `hud.py` reads the compass and which way the scene moves (`motion`: turning is taken out, so running sideways or diagonally counts right), `track.py` turns that into an estimated position with a walking and a running speed, and each look at your map corrects it and your pace
- Exact position: right-click a stop on the in-game map. `marks.py` reads the distance the game writes above your pin, or above the landing zone of your ordered helicopter, and `Tracker.mark` pulls the dot, your pace and your direction to where they agree
- When something cannot be read, the page says so (`Watcher.health`), and the bottom of Quests lists when each thing was last read
- Live dot: a second thread reads the compass and steps many times a second, and compares the scene about eight times (`FastCompass` matches `data/compass.npy`, a picture of the whole compass ring built from the game; if a patch changes the compass it falls back to slow text reading), the page asks `/me` just as often and glides between answers
- Your trip stays: accepting quests adds stops right beside your route but never swaps or reorders it (`planner.hold`); a clearly better trip is offered with a Switch button
- Shortest walk: landing zone, stop order and way out are weighed together, with the steps of each quest in order (`planner.ways`, up to 10 stops). On a trip you are already on, a clearly shorter way is only offered
- Quest list: when the game's own count for a region is fully read, quests no longer in it are dropped (`state.see_groups`)
- Learning how you move: `learn.py` keeps each walk between two map checks as a few numbers and works out your walking and running speed, compass offset and more. From 8 walks on it is used, but only while it beats the simple way on walks it was not worked out from
- Helicopter flights: on board the game hides your arrow, so the green helicopter and the air traffic list are read instead; look at the map once in the air
- How to do each step: explanation, pictures, keys, door codes and where to find them, in every quest's dropdown and on every stop. From the community wiki (gray-zone-warfare.fandom.com, CC BY-SA), fetched by each PC for itself and linked under each quest
- Trips that move on: a step is done when your in-game map or Tasks screen ticks it, when a notice names it, or when you reach a "go there" step. If you were there and left, it only asks; the step stays on your route. XP is never used, discovering a place gives it too; already near the stops means no flight
- Fewer failed tasks: each trip says what to accept and what to leave. `state.py` (`losses`) notes which tasks failed while you were on them and which stayed
- What a quest leads to: `Planner.opens` counts the quests after it in its chain, and trips prefer quests that lead to more
- Outposts before big trips: `planner._back` suggests taking one when a respawn there saves more walking than it costs, never halfway through a trip, never one that was just captured
- Flying out: every trip ends at a landing zone (`out`), which counts in the stop order and is not beside a known enemy outpost if there is another; after the last stop the way out stays first (`leave`) until you are gone
- Loot log: `loot.py` reads the "Take / Loot" prompt and the looting screen, notes what was found where in `data/state.json` (`finds`) and ranks your own spots; a container whose place is known also steadies the dot
- Keep or sell: shown on the page while you look at an item. It counts quests, hideout levels you have not built yet and crafting recipes. Prices come from gzwitems.com, `python -m gzwhelper.prices` refreshes them after a patch
- 3D is put aside: `SHOW_3D = True` in `app.py` brings back the Scan button and the 3D boxes
- Scan: `scan.py` records a walk in colour to `data/scans` (3 GB at most, only while switched on) so a place can be rebuilt in 3D; `towns.py` and `town.js` show the 3D view once a place is marked `ready` in `data/sites.json`
- 3D buildings: `tools/sfm/Scripts/python.exe tools/build_place.py data/scans/<scan> --id <id> --name "<name>"` turns one walk into a building in `data/places`; it then shows as a blue 3D box on the map. It uses [pycolmap](https://github.com/colmap/colmap) (where you stood), [Brush](https://github.com/ArthurBrussee/brush) v0.3.0 (photos to 3D, runs on AMD cards, `tools/brush`) and [GaussianSplats3D](https://github.com/mkkellogg/GaussianSplats3D) (the viewer, `gzwhelper/lib/splats.js`). Open the in-game map once or twice during a walk so the building can be placed; otherwise give `--pin`
- Icons: `gzwhelper/lib/icons.js`, from [game-icons.net](https://game-icons.net) under CC BY 3.0, artists credited in `icons.LICENSE`; the app's own icon is `gzwhelper/app.ico`
- Live testing page: `/live`, fed by `python -m gzwhelper.live`
- Raid recording: readings and small game views in `data/raids` (300 MB at most, off until you switch it on under "How well it follows you"), only for testing the tracker. It stays on the PC; delete the folder once the tracker is tuned
- Outposts: names, owner (triangle colour) and lock timer are learned from your own map as you view it
- Hideout: `hideout.py` picks the stations with the fewest missing parts that meet your hideout quest; part counts come from the station cards you open
- Locked chests: containers within 6 m of a locked door, so likely but not confirmed
- Tests: `.venv\Scripts\python.exe -m pytest -q`

`data/` holds your progress, game pictures and the guide data. Do not publish it: the guide's sources do not allow that.
