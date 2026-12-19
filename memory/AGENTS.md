# Memory index

<!-- IMMUTABLE HEADER: do not edit the text above the BEGIN marker. -->

This folder holds memories for agents. Humans read `docs/` instead.

- One memory is one file. Many agents can write at the same time without a lock.
- Each file starts with front matter: `gist: "Read me when: <situation>"`.
- Edit the existing file for a topic. Do not add a second file for the same topic. Record the date, the observation and the conditions. State when the observation may become obsolete.
- **Do not put PII, secrets, keys, tokens, passwords, personal paths, private host names or raw logs in a memory**, because Git tracks memory files and they can become public.
- Write in Simplified Technical English (ASD-STE100).
- This file is generated. Run `python3 scripts/build_indexes.py` after any change. Do not edit the list below by hand.

Read the list. Open only the files whose "Read me when" line matches your task.

<!-- BEGIN GENERATED INDEX -->

* [vips-cli-surface.md](./vips-cli-surface.md)
  Read me when: you run the vips command-line tools by hand, or build a vips command by analogy with ImageMagick or ffmpeg flags.

<!-- END GENERATED INDEX -->
