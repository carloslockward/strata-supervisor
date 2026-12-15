# Third-party notices

Strata Supervisor is a web UI that drives [Strata](https://github.com/Niko1221/Strata). Its image is built
`FROM` the official Strata image (`ghcr.io/niko1221/strata`, tag `<STRATA_VERSION>-<STRATA_FLAVOR>` from the build
arguments in the `Dockerfile`, the label `strata.base` of every image names it). This repository contains the web UI's own
source code and one third-party file, markdown-it (below); Strata and everything in its image are not copied into
this repository and are not modified.

## Strata

- **License:** MIT License
- **Source:** https://github.com/Niko1221/Strata (the release tag matching `STRATA_VERSION`)
- **Copyright:** (c) 2026 Niko1221 and the Strata contributors

```text
MIT License

Copyright (c) 2026 Niko1221 and the Strata contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## markdown-it (the chat's Markdown)

`app/frontend/js/vendor/markdown-it.js` is `dist/browser/markdown-it.esm.min.mjs` of the npm package
`markdown-it` 15.1.0, unchanged (https://github.com/markdown-it/markdown-it). It bundles the npm packages
`linkify-it`, `mdurl`, `uc.micro`, `punycode.js` (all MIT) and `entities` (BSD-2-Clause), and four small helper
functions of `@oxc-project/runtime` (`typeof`, `toPrimitive`, `toPropertyKey`, `defineProperty`; MIT, taken from
Babel's helpers) that its build tool adds.

| Component | License | Copyright |
|---|---|---|
| markdown-it | MIT | (c) 2014 Vitaly Puzrin, Alex Kocharin |
| linkify-it | MIT | (c) 2015 Vitaly Puzrin |
| mdurl | MIT | (c) 2015 Vitaly Puzrin, Alex Kocharin; its `.parse()` is based on Joyent's node.js `url` code, (c) Joyent, Inc. and other Node contributors (MIT) |
| uc.micro, punycode.js | MIT | Mathias Bynens |
| entities | BSD-2-Clause | (c) Felix Böhm |
| @oxc-project/runtime helpers | MIT | (c) 2014-present Sebastian McKenzie and other contributors |

markdown-it's license (the MIT text of the other MIT packages is the same, with their copyright lines above):

```text
Copyright (c) 2014 Vitaly Puzrin, Alex Kocharin.

Permission is hereby granted, free of charge, to any person
obtaining a copy of this software and associated documentation
files (the "Software"), to deal in the Software without
restriction, including without limitation the rights to use,
copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the
Software is furnished to do so, subject to the following
conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES
OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR
OTHER DEALINGS IN THE SOFTWARE.
```

entities' license:

```text
Copyright (c) Felix Böhm
All rights reserved.

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met:

Redistributions of source code must retain the above copyright notice, this list of conditions and the following disclaimer.

Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the following disclaimer in the documentation and/or other materials provided with the distribution.

THIS IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS,
EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## Components inside the Strata base image

These ship unchanged in the official Strata image this image is built on. They are listed here for
information; their licenses and notices are those of the Strata image and of the projects themselves
(see Strata's repository, including `engine/third_party/`, and its `tools/docker/Dockerfile`):

| Component | License | Source |
|---|---|---|
| Strata Terminal and engine package | MIT | https://github.com/Niko1221/Strata |
| llama.cpp's gguf-py and Hugging Face converter (`strata-gguf-py`, model preparation tools) | MIT | https://github.com/ggml-org/llama.cpp |
| Python 3.12 (bundled with the Strata Terminal) | Python Software Foundation License | https://www.python.org/ |
| tini | MIT | https://github.com/krallin/tini |
| Ubuntu 24.04 base image and packages | various (per package) | https://ubuntu.com/ |
| NVIDIA CUDA runtime libraries (`cuda` flavors) | NVIDIA CUDA Toolkit EULA (redistributable parts) | https://docs.nvidia.com/cuda/eula/ |
| AMD ROCm runtime libraries (`rocm` flavors) | various open-source licenses (mostly MIT) | https://github.com/ROCm |

The NVIDIA driver itself is not in the image; it comes from the host through the NVIDIA Container Toolkit
(on Unraid: the Nvidia-Driver plugin).

## Models

Strata downloads model files on the first load of a model. They are not part of this project or its image,
and each model comes with its own license; check the model's page before using it.

## Logo

`app/frontend/logo.svg` and `unraid/strata-supervisor.png` are original work for this project (MIT): a power
symbol above three bars. The shape of the bars follows the Strata logo to show that this is a front end for
Strata, not to suggest that it is an official part of it. Strata's logo file is not used.

## Distributing the built image

A published image contains the Strata base image and everything listed above. Keep this notice with it.
The corresponding sources stay available upstream at the links above.
