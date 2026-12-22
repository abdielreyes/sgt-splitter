# Third-party software

Sgt. Splitter's own license ([LICENSE.md](LICENSE.md)) covers only the code in this repository. The setup downloads the following from their publishers. They are not included in this repository or in the release files, and keep their own terms.

| Component | License | Commercial use |
|---|---|---|
| audio-separator, Demucs code, Whisper code, FastAPI, Uvicorn, PyTorch, NumPy, SciPy, librosa, yt-dlp, uv, Deno and most other packages | MIT, BSD, Apache 2.0, ISC, PSF or Unlicense | Allowed |
| certifi, tqdm | MPL 2.0 | Allowed; share changes made to their files |
| soxr | LGPL 2.1 or later | Allowed when used as an unmodified, replaceable library |
| FFmpeg | GPL or LGPL, depending on the build | Allowed as a separate program; redistributing it carries GPL duties |
| AMD ROCm, NVIDIA CUDA libraries | Their vendors' terms | Read them before redistributing |
| diffq (requested by audio-separator, not used; only `setup.ps1` still installs it) | CC BY-NC 4.0 | Not allowed: leave it out |
| **BS-Roformer SW model** | **No clear license; at least one project lists it as CC BY-NC-SA 4.0** | **Not cleared** |
| **Demucs models** `htdemucs`, `htdemucs_6s` | **Unclear; the author says the 6-stem model is likely CC BY-NC** | **Not cleared** |
| Whisper `large-v2` and `turbo` models | MIT | Allowed |

YouTube downloads and lyrics from LRCLIB are also subject to YouTube's terms and to the rights of the music's owners.

## Included in the release files

The launcher is written in Go and contains parts of its standard library:

```
Copyright 2009 The Go Authors.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are
met:

   * Redistributions of source code must retain the above copyright
notice, this list of conditions and the following disclaimer.
   * Redistributions in binary form must reproduce the above
copyright notice, this list of conditions and the following disclaimer
in the documentation and/or other materials provided with the
distribution.
   * Neither the name of Google LLC nor the names of its
contributors may be used to endorse or promote products derived from
this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```
