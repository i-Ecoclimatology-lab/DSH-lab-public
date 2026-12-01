# DeepSeek Harness

English | [中文](README.zh.md)

DeepSeek Harness (`dsh`) is an open-source agent harness developed by [DeepSeek AI](https://deepseek.com).

It is built on an **everything-is-a-plugin** architecture and powered by [Cordis](https://github.com/cordiverse/cordis), whose design is described in [_A Programming Paradigm for Spatiotemporal Composability_](https://arxiv.org/abs/2608.25512).

Documentation: [https://deepseek-harness.github.io/deepseek-harness/](https://deepseek-harness.github.io/deepseek-harness/)

## Developer preview

DeepSeek Harness is in _developer preview_ and iterating rapidly. **THERE WILL BE COMPATIBILITY-BREAKING CHANGES.**

Review the [safety notice](SAFETY.md) before running the project.

## Run

### Run from `npm`

Install `Node.js`, then run:

```sh
npx @deepseek-ai/dsh web
```

The command starts the Web UI at `http://127.0.0.1:3080` by default and opens it in the default browser for a local launch. An SSH launch only prints the host URL because the SSH client or editor owns the local forwarded address. Pass `--no-open` to run the server without opening a browser. See [Web UI guide](docs/user/guide/index.md).

### Run from source

To run from a repository checkout:

```sh
git clone https://github.com/deepseek-ai/deepseek-harness.git
cd deepseek-harness
pnpm install
pnpm run build
pnpm dsh web
```

`pnpm run build` prepares the repository artifacts. `pnpm dsh web` uses those built artifacts without rebuilding.

### Install and use the DSH-lab fork

This team fork is based on DSH `0.2.1-rc.2` and includes GitHub Copilot sign-in and Auto model selection, optional Copilot SDK delegation, turn usage summaries, background notification sounds, and updated Web compaction defaults.

Requirements: Node.js `^22.19.0` or `>=24.0.0`, and pnpm `11.28.5`.

```sh
git clone https://github.com/i-Ecoclimatology-lab/DSH-lab.git
cd DSH-lab
npm install --global pnpm@11.28.5
pnpm install
pnpm run build
pnpm dsh web
```

To use the additions:

- **GitHub Copilot models:** open **Settings → Models**, choose **Sign in with GitHub Copilot**, complete the GitHub authorization flow, then select a Copilot model or **Auto**. Usage details appear at the end of a turn when the provider supplies them.
- **Copilot SDK delegation (optional):** authenticate the Copilot CLI, then enable the `subagent-copilot-sdk` entry in the Web profile's `cordis.patch.yml`. Its `subagent_copilot` tool is separate from the main model picker, disabled by default, and requires an explicit DSH tool allowlist. See the [provider guide](packages/subagent/subagent-copilot-sdk/README.md).
- **Compaction:** the Web presets use `thresholdRatio: 0.3`, `retainRatio: 0.12`, `headroomTokens: 65536`, and `maxOverflowRetries: 3`. A profile or local patch can override these values.
- **Usage and notifications:** turn duration, model, and reported credits are shown in the conversation footer. Background completion and approval sounds are enabled by default and can be changed under **Settings → General → Background notification sounds**. Interact with the DSH page once after opening it to unlock browser audio.

## Community and support

- Submit feedback or bug reports through [GitHub Discussions](https://github.com/deepseek-ai/deepseek-harness/discussions).
- Add the [`dsh-plugin`](https://github.com/topics/dsh-plugin) topic to your plugin repository for discoverability.
- Join <a href="https://discord.gg/4MrtZUhpxg">DeepSeek Harness Discord community</a>.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Development

Start with the [development guide](docs/development.md) and [architecture documentation](docs/architecture.md).

`pnpm run dev:web` builds, serves, and rebuilds client bundles on source edits in one terminal, and `make help` lists the matching Make targets for Web and Desktop; the guide's application commands section owns the full table.

For agents, follow [AGENTS.md](AGENTS.md).

## Citation

```bibtex
@misc{deepseek-harness2026,
  title={DeepSeek Harness: Everything is a Plugin},
  author={DeepSeek-AI},
  year={2026},
  publisher={GitHub},
  howpublished={\url{https://github.com/deepseek-ai/deepseek-harness}},
}
```

## License

[MIT](LICENSE)

Third-party dependencies and their licenses are disclosed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
