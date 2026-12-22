# Sgt. Splitter

*Sgt. Splitter's Lonely Stems Club Band.* Split a song into stems on your own GPU, mix them on a tape deck, change the speed like a tape machine, follow the chords and lyrics, and download the result. Everything stays on your computer.

## Download
Get the file for your computer from the Releases page. Nothing else is needed: the first start installs everything into its own folder, shows its progress in the browser, and can take a while. Later starts are quick.

- **Windows 11 with an NVIDIA or AMD graphics card:** `Sgt-Splitter-Windows.exe`. It is not signed, so Windows may warn: choose *More info*, then *Run anyway*. It detects the card by itself. Needs about 20 GB free and a recent driver: AMD 26.2.2 or newer, NVIDIA 580 or newer (560 is enough for cards before the RTX 50 series).
- **Mac with an M-series processor:** `Sgt-Splitter-Mac.zip`. Unzip and open `Sgt-Splitter`. It is not notarized, so macOS blocks it the first time: allow it in *System Settings > Privacy & Security > Open Anyway*.
- **64-bit Linux with an NVIDIA or AMD graphics card:** `Sgt-Splitter-Linux.tar.gz`. Extract it and run `./Sgt-Splitter` in a terminal. NVIDIA needs the proprietary driver, 580 or newer (560 for cards before the RTX 50 series). AMD needs a recent kernel, your user in the `render` and `video` groups, and about 16 GB of disk space. Installation is tested, but no song has been split on a Linux graphics card yet.

Keep the window that opens; closing it quits the app. Songs, models and the installation live in `%LOCALAPPDATA%\SgtSplitter` on Windows `~/Library/Application Support/SgtSplitter` on a Mac and `~/.local/share/SgtSplitter` on Linux. Delete that folder to uninstall, after saving any songs you want to keep.

### Updates
From version 1.2.0 on, the app looks for a newer version on GitHub each time it starts, checks the file against its published checksum and replaces itself before opening. Songs, lyrics and notes are not touched. Turn it off in **Settings**, or set `SGT_SPLITTER_NO_UPDATE=1`. If anything fails, the current version keeps working. Older versions need one last manual download.

### Free up space
**Settings > Storage** shows what each AI model takes and deletes the ones you choose; they download again when needed. It also removes models of earlier versions and temporary files. Songs, lyrics and notes are never deleted there.

## Run from source

**Mac with an M-series processor** (needs [Homebrew](https://brew.sh)):
```bash
./setup.sh   # once
./run.sh     # opens http://127.0.0.1:8000
```

**Windows 11 with an NVIDIA or AMD GPU** (needs Python 3.12):
```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1   # once
powershell -ExecutionPolicy Bypass -File .\run.ps1     # opens http://127.0.0.1:8000
```

Setup downloads several GB, and the AI models download on first use. Lyrics transcription uses the largest model: allow about 10 GB of free memory, so a 16 GB Mac may be tight. Splitting needs a GPU and never falls back to the CPU.

## YouTube links
Paste a link to a single video (up to 20 minutes). This needs Node.js or Deno installed. Only download music you have the right to use. If downloads stop working, YouTube has probably changed something; update with:
```
.venv/bin/python -m pip install -U yt-dlp yt-dlp-ejs              # Mac
.\.venv\Scripts\python.exe -m pip install -U yt-dlp yt-dlp-ejs    # Windows
```

**"YouTube is blocking anonymous downloads"**: turn off any VPN and try again later. If it persists, you can use your own YouTube session:
1. Follow [yt-dlp's guide to exporting YouTube cookies](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies).
2. Save the file as `cookies.txt` in this folder, or in the installation folder if you use a download. No restart is needed.

That file gives access to the account, so never share it (git ignores it). YouTube may suspend accounts used for downloading, so prefer a secondary one.

## Instruments and quality
Choose 4 stems, 6 stems, vocals and backing, or Custom to pick the instruments yourself. Everything you do not pick goes together into "other". **Split again** redoes a song with other options and keeps its lyrics and notes.

| Quality | AI model | Piano | Guitar | Bass | Drums | 4-minute song |
|---|---|---|---|---|---|---|
| Fast | Demucs 6 stems | 1.0 | 0.2 | 3.9 | 8.4 | 16 s |
| **Balanced** (recommended) | BS-Roformer SW | 8.5 | 4.4 | 10.6 | 13.6 | 46 s |
| Best | BS-Roformer SW, averaged 3 times | 8.6 | 4.6 | 10.7 | 13.8 | 150 s |

Separation quality is SDR in dB, higher is better, measured on 8 songs from [BabySlakh](https://zenodo.org/records/4603870) with an RX 7800 XT. Those songs use sampled instruments and have no vocals, so real recordings will differ. Guitar is still the hardest instrument. Cards with less than 5.5 GB of memory use shorter windows automatically, which costs about 0.5 to 2 dB. The first use of a quality downloads its model (BS-Roformer: 700 MB).

Chords (level of detail, how often they change, half or double tempo) and lyrics transcription (Fast, Balanced, Best) have their own options in the player.

## Varispeed and 440
Pitch and speed move together, with no time-stretching. "Play in 440" uses the estimated tuning of the song. The estimate only knows the distance to the nearest semitone, so if the recording is off by more than half a semitone, add the -1 / +1 semitone buttons. You can also type the tuning yourself.

## Chords and BPM
Detected automatically after splitting, in a few seconds on the CPU, and also for songs split before this feature existed. Both follow the varispeed. They are estimates: 7ths and sus chords are the least certain, slash chords and time signatures are not detected, and the BPM can come out at half or double what you would count.

## Tape controls
Rewind and Forward keep winding until you press Play, Pause or Stop. Stop keeps the marker where it is; press it again to go to the beginning. Space plays and pauses.

## Lyrics and notes
Saved automatically with each song in `data/<song>/text.json`. Lyrics can be written by hand, transcribed from the vocals by Whisper large-v2 on the GPU (about 3 GB, downloaded on first use), or searched on [LRCLIB](https://lrclib.net), which receives only the text in the search box. Transcriptions contain mistakes: check them. Lines may start with a time, `[01:23.45]`, which makes them follow the song.

## Development
See [AGENTS.md](AGENTS.md) for the architecture, commands and known traps.

## Credits
[python-audio-separator](https://github.com/nomadkaraoke/python-audio-separator), [Demucs](https://github.com/facebookresearch/demucs), BS-Roformer SW by jarredou, [Ultimate Vocal Remover](https://github.com/Anjok07/ultimatevocalremovergui), [Whisper](https://github.com/openai/whisper), FFmpeg.

## License
Free for noncommercial use under the [PolyForm Noncommercial License 1.0.0](LICENSE.md). You may use, change and share it for personal projects, study, research and other noncommercial purposes, keeping the license and its notice. Commercial use, including offering it as part of a paid product or service, needs separate permission from the author.

This covers the code in this repository. The libraries and AI models it downloads have their own licenses, some of them noncommercial: see [THIRD-PARTY.md](THIRD-PARTY.md).
