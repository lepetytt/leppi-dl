# Sources: what works where

Checked in December 2026. Limits change; when something looks odd, check the site.

## Hugging Face

`hf download` already uses several streams. Since version 2.8.0 (17 December 2026) it survives a break within one run, but if the command itself is stopped and started again, the file starts over ([issue 4196](https://github.com/huggingface/huggingface_hub/issues/4196)).

On a weak connection take files one by one: `dl.py get "https://huggingface.co/<repo>/resolve/main/<file>"`. It will hardly be faster, but it resumes. Gated repositories need a token through `--headers` (`Authorization: Bearer …`).

## Google Drive

- A public file: `https://drive.usercontent.google.com/download?id=<id>&confirm=t`. Drive copes badly with many connections and sometimes sends the whole file instead of a part. Start with `-n 1`.
- "Quota exceeded": nothing to speed up. Waiting a day or making a copy in one's own Drive helps.
- A whole folder is packed on the fly: it cannot be split or resumed. Take files one by one.

## Google Takeout

Each archive can be downloaded 5 times and lives about a week. Don't split it: it is not known whether every connection counts as a download. `-n 1`.

## GitHub

Release files can be split and resumed, but they are fast anyway. The source archive ("Download ZIP") is built on the fly: for a big repository `git clone --depth 1` is safer.

## archive.org, distant servers, private clouds

Splitting helps most here. Measure with `check --speed`.

archive.org keeps checksums at `https://archive.org/metadata/<item name>`: every file has `md5` and `sha1`, either works with `--sum`.

## Servers with strict limits

Wikimedia allows no more than 3 connections, arXiv 1. The Hetzner and OVH test servers refuse extra ones.

## Video sites

If there is an `.m3u8` link and the person may download the video, use `dl.py hls`. YouTube is not supported. For one's own videos there: YouTube Studio → Download, or Google Takeout for all of them.
