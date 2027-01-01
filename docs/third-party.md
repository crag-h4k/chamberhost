# Software chamberhost uses

The [MIT license](../LICENSE) applies to the original scripts, deployment definitions,
tests and documentation in `crag-h4k/chamberhost`. This tree contains no upstream
source distribution, container image, voice model, executable, provider account or
prebuilt database. Installation fetches software directly from its publishers.

## Runtime

The [Dockerfile](../Dockerfile) uses the official [Node 24.21.0](https://github.com/nodejs/node/blob/v24.21.0/LICENSE)
Debian trixie image, pinned by digest. Node includes third-party notices. The
distribution packages have individual terms under `/usr/share/doc/*/copyright`.
The two npm package versions are exact; transitive dependency versions and
Debian updates can change between fresh builds. These are compatibility pins,
not a claim of bit-for-bit reproducibility.

* [OpenChamber v2.10.2](https://github.com/openchamber/openchamber/blob/v2.10.2/LICENSE),
  `@openchamber/web`, MIT. The release's repository license is the source of
  the notice below; the npm metadata omits a license field. Its package
  [declares](https://github.com/openchamber/openchamber/blob/v2.10.2/packages/web/package.json)
  Node >=24.14.0 and OpenCode >=2.2.4.
* [OpenCode v2.6.1](https://github.com/anomalyco/opencode/blob/v2.6.1/LICENSE),
  `@opencode/cli`, MIT. The package installs the platform-specific executable.

Their MIT notices have the same terms:

```text
MIT License

OpenChamber: Copyright (c) 2025 Bohdan Triapitsyn
OpenCode: Copyright (c) 2025 opencode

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

## Optional software

* [Gum](https://github.com/charmbracelet/gum/blob/main/LICENSE), MIT, is a
  separately installed terminal program.
* [CLIProxyAPI v7.3.19](https://github.com/router-for-me/CLIProxyAPI/blob/v7.3.19/LICENSE)
  is MIT. [Tailscale v1.106.6](https://github.com/tailscale/tailscale/blob/v1.106.6/LICENSE)
  is BSD-3-Clause. The hosted service has separate terms.
* [Caveman bin-v2.1.0](https://github.com/JuliusBrussee/caveman/blob/bin-v2.1.0/LICENSING.md)
  covers this proxy and [MCP binary](https://github.com/JuliusBrussee/caveman/blob/bin-v2.1.0/mcp/BINARY_LICENSE.md)
  under Apache-2.0. See the release's [NOTICE](https://github.com/JuliusBrussee/caveman/blob/bin-v2.1.0/NOTICE).
  The Linux SHA-256 values in [provision.py](../src/provision.py) come from that release's asset
  digests. Check the terms again before substituting older artifacts.
* [restic 0.19.1](https://github.com/restic/restic/blob/v0.19.1/LICENSE) is BSD-2-Clause.
* The Authentik blueprint targets an existing proxy provider installation.
  [Authentik 2026.8.3](https://github.com/goauthentik/authentik/blob/version/2026.8.3/LICENSE)
  has an MIT core, separate enterprise terms and other exceptions.
  The memory integration speaks MCP to an existing
  [OpenViking](https://github.com/volcengine/OpenViking/blob/v0.5.1.1/LICENSE)
  server (AGPLv3 at v0.5.1.1). Neither server is packaged here.
* OpenChamber downloads optional speech models on request. Check the selected
  model's license, including any restrictions on use or redistribution.

If you distribute built images or binaries, inventory the actual packages and
model files in that build, retain upstream copyrights, licenses and NOTICE
files, and satisfy applicable source and modification obligations. Publishing
this source tree alone does not grant rights to redistribute those artifacts.
