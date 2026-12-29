# ADR-0019: Naming styles are data files, not plugins

- **Status:** Accepted; extends [ADR-0015](0015-ui-naming-styles.md)
- **Date:** 2026-12-25
- **Since then:** six built-in styles and four pictures (2026-12-29)

## Context
ADR-0015 gave the web UI three naming styles in one table in the web app's code. Users should be able to define their own, so the styles move out of the code ([F-050](../features/F-050-own-naming-styles.md)). A style is 46 words, a title, a hint and the choice of a picture. It has no behaviour.

## Decision
A naming style is one YAML file. The built-in three are in `src/fathom/resources/names/`, and the web app is built from those same files. The owner's own are in `<home>/names/<id>.yaml`: a built-in style as `base`, and only the words that differ. They are made in Settings → Appearance, in an editor, or by importing a file. A style may choose one of the pictures Fathom has (`none`, `fleet-map`); it cannot bring one.

What ADR-0015 fixed stays: only labels change, the vault, API and agents keep the formal names, and the choice of style is kept in the browser. The words a style uses for an initiative, a platform and a community are also read by the worklog and quick capture.

## Alternatives considered
- **Edit the words in the browser only:** the smallest change, but nothing to share, and the worklog could not learn the words.
- **A kind of plugin:** Fathom's plugins carry agents, approval rules, servers and secrets, and only the bundled ones load. Installing a user's own would need a trust model that a list of words does not.
- **Theme plugins with code:** could draw new pictures, but another person's code would run in the page that holds the access token.

## Consequences
A shared style file is safe to import: it is checked, holds only text, and is shown as text. A word added to Fathom later has a value in every style, from its base. A new picture is a change to Fathom's code. The web build reads files outside `web/`, so the Docker build copies them in.
