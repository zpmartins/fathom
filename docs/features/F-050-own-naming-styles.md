# F-050: Your own naming styles

| | |
|---|---|
| **Status** | Shipped |
| **Phase** | 2 |
| **Depends on** | F-011, F-021 |
| **Decisions** | [ADR-0015](../decisions/0015-ui-naming-styles.md), [ADR-0019](../decisions/0019-naming-styles-are-data-files.md) |

## Summary
Besides the six built-in styles (plain, formal, nautical, Galaxy, Epic quest, Pirates), you can define your own names for what the web UI shows: missions and stations, bets and squads, OKRs and products. A style is a small file you can edit on screen and share.

## Why
Every organisation has its own words for goals, projects and teams. The built-in styles were in the code, so using other words meant changing Fathom.

## User stories
- As the owner, I want the screens to use my organisation's words, so that they read naturally.
- As the owner, I want to share my words with a colleague as one file.

## Behaviour
1. Settings → Appearance → Names shows the built-in styles and yours as cards. Pick one to use it, in this browser.
2. **New style** opens the editor, starting from the style on screen: a name, a description, the built-in style to start from, a picture, and a box for each word. An empty box shows, in grey, the word you get from the style you start from. **Save and use** saves the file and switches to it.
3. **Edit**, **Export** and **Delete** are under each style of yours. Saving keeps comments you wrote in the file. Deleting the style in use goes back to plain.
4. **Import a file** adds a style someone shared, kept as they wrote it. You can also put the file in the folder yourself.
5. A file that does not work is named with the reason and not used; the other styles still work. Words Fathom does not know (a typo, or a newer Fathom's) are listed under the style. While the style in use is missing, the screens show plain names.
6. **Picture:** any style can show one of four maps on an initiative's page. On each, every platform travels toward the initiative's goal, and how far it has come is the share of its tasks done. A map's own words ("Under sail", "Landed") stay.

   | Picture | Style | Platforms are | They travel to | Colours |
   |---|---|---|---|---|
   | Fleet map (`fleet-map`) | Nautical | ships | a port with a lighthouse | follow the colour theme |
   | Star map (`star-map`) | Galaxy | starships | a ringed planet | a night sky, in light mode too |
   | Quest map (`quest-map`) | Epic quest | companies on foot | a fire mountain | parchment |
   | Treasure map (`treasure-map`) | Pirates | galleons with a black flag | an X and a chest | a sun-bleached chart |

   Three colour themes go with the last three: **Starfield**, **Old map** and **Black flag**. Names and colours are separate choices, so any mix works.
7. **Worklog and quick capture:** your words for an initiative, a platform and a community say what kind of page the next name is, as the built-in ones do: "fixed the space station billing". They work whichever style a browser shows. If a word means something else in a built-in style, yours is tried first.
8. Inside sentences names are written small, except words with capitals of their own (OKRs).

## Interfaces
| Interface | What the user does |
|---|---|
| Web UI | Settings → Appearance → Names |
| File | `<home>/names/<id>.yaml` ([format](../architecture/configuration.md#naming-styles)) |
| API | `GET`/`POST /api/names`, `POST /api/names/import`, `PUT`/`DELETE /api/names/{id}`, `GET /api/names/{id}/file` |
| CLI, MCP | none |

## What it touches
- **Vault:** nothing. Pages, tags and fields keep the formal names.
- **Agents:** nothing. Their prompts keep the formal names, and they cannot change styles: the folder is in the Fathom home.
- **Configuration:** the `names/` folder.
- **Approvals:** no new tools.
- **Code:** `core/names.py`, `web/names_api.py`, `resources/names/`, `core/worklog.py` (`_cue`), `web/src/naming.ts`, `web/src/screens/settings/NamingStyles.tsx`, `web/yaml-plugin.ts`; the maps in `web/src/components/fleetmap.tsx`, `mapscenes.tsx` and `web/src/pictures.css`.

## Acceptance criteria
- [x] The built-in styles are files in the same format, and the web app and the server read the same ones.
- [x] A style can be made, changed, exported, imported and deleted on screen, and is used on every screen.
- [x] Only the changed words are saved; the others follow the base style.
- [x] A broken file is reported with its reason and never stops the app or another style.
- [x] The worklog and quick capture understand an own style's words.
- [x] Any style can use any of the four maps.
- [x] The Galaxy, Epic quest and Pirates styles name every word, and open on every screen without errors.

## Names and artwork
The built-in styles are genres, not somebody's film, book or game: common words, and drawings that are Fathom's own. Use no brand names, logos, characters, known designs, fonts or quotes when you change them.

## Out of scope
Pictures of your own, colours (colour themes are a separate setting), translating the whole interface, and changing the words agents use.

## Open questions
None.
