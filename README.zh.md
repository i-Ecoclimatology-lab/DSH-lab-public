# DeepSeek Harness

[English](README.md) | 中文

DeepSeek Harness（`dsh`）是由 [DeepSeek AI](https://deepseek.com) 开发的开源 agent harness（智能体框架）。

它构建于**一切皆插件**的架构之上，由 [Cordis](https://github.com/cordiverse/cordis) 驱动，其设计参见论文 [_A Programming Paradigm for Spatiotemporal Composability_](https://arxiv.org/abs/2608.25512)。

文档：[https://deepseek-harness.github.io/deepseek-harness/](https://deepseek-harness.github.io/deepseek-harness/)

## 开发者预览

DeepSeek Harness 处于 _开发者预览_ 阶段，正在快速迭代。**未来将出现破坏兼容性的变更。**

运行本项目前，请阅读[安全说明](SAFETY.zh.md)。

<a id="run"></a>

## 运行

### 通过 `npm` 运行

安装 `Node.js`，然后运行：

```sh
npx @deepseek-ai/dsh web
```

该命令默认会在 `http://127.0.0.1:3080` 启动 Web UI，本机启动时还会用默认浏览器打开页面。通过 SSH 启动时只打印宿主机 URL，因为本地转发地址由 SSH 客户端或编辑器持有。传入 `--no-open` 可仅运行服务器而不打开浏览器。详见 [Web UI 指南](docs/user/guide/index.zh.md)。

<a id="run-from-source"></a>

### 从源码运行

如需从仓库源码运行：

```sh
git clone https://github.com/deepseek-ai/deepseek-harness.git
cd deepseek-harness
pnpm install
pnpm run build
pnpm dsh web
```

`pnpm run build` 会准备仓库产物。`pnpm dsh web` 会直接使用这些已构建产物，不会重新构建。

### 安装并使用 DSH-lab 团队版本

此团队版本基于 DSH `0.2.1-rc.2`，增加了 GitHub Copilot 登录与 Auto 模型选择、可选的 Copilot SDK 委派、单轮用量摘要、后台提示音以及更新后的 Web 上下文压缩默认值。

环境要求：Node.js `^22.19.0` 或 `>=24.0.0`，以及 pnpm `11.28.5`。

```sh
git clone https://github.com/i-Ecoclimatology-lab/DSH-lab.git
cd DSH-lab
npm install --global pnpm@11.28.5
pnpm install
pnpm run build
pnpm dsh web
```

启用新增功能：

- **GitHub Copilot 模型：** 打开 **Settings → Models**，选择 **Sign in with GitHub Copilot** 并完成 GitHub 授权，然后选择 Copilot 模型或 **Auto**。提供方返回用量信息时，对话结束后会显示相应用量。
- **Copilot SDK 委派（可选）：** 先登录 Copilot CLI，再在 Web profile 的 `cordis.patch.yml` 中启用 `subagent-copilot-sdk` 条目。其 `subagent_copilot` 工具与主模型选择器相互独立，默认禁用，并要求显式配置 DSH 工具允许列表。详见[提供方指南](packages/subagent/subagent-copilot-sdk/README.zh.md)。
- **上下文压缩：** Web preset 默认使用 `thresholdRatio: 0.3`、`retainRatio: 0.12`、`headroomTokens: 65536` 和 `maxOverflowRetries: 3`。Profile 或本地 patch 可以覆盖这些值。
- **用量与提示音：** 对话结束后会显示单轮耗时、模型和已回报的 credits。后台任务完成及审批提示音默认开启，可在 **Settings → General → Background notification sounds** 中调整。打开 DSH 后需先与页面交互一次，以解锁浏览器音频。

## 社区与支持

- 通过 [GitHub Discussions](https://github.com/deepseek-ai/deepseek-harness/discussions) 提交反馈或 bug 报告。
- 为你的插件仓库添加 [`dsh-plugin`](https://github.com/topics/dsh-plugin) 话题，便于被发现。
- 欢迎加入 DeepSeek Harness 企微群！扫描下方二维码填写入群问卷，小助手会定期发送入群邀请。

<table>
  <thead>
    <tr>
      <th align="center">入群问卷</th>
      <th align="center">微信公众号</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td align="center"><a href="https://trtgsjkv6r.feishu.cn/share/base/form/shrcnIt5twSVdLGD52KJBckGCgg"><img src="https://cdn.deepseek.com/harness/readme/community-wecom-survey.png" alt="DeepSeek Harness 入群问卷二维码" width="180" height="180"></a></td>
      <td align="center"><img src="https://cdn.deepseek.com/harness/readme/community-wechat-official-account.png" alt="DeepSeek Harness 团队微信公众号二维码" width="180" height="180"></td>
    </tr>
  </tbody>
</table>

## 参与贡献

参见 [CONTRIBUTING.md](CONTRIBUTING.zh.md)。

## 开发

请先阅读[开发指南](docs/development.zh.md)与[架构文档](docs/architecture.zh.md)。

`pnpm run dev:web` 会在一个终端里完成构建、启动，并在源码修改时重建 client bundle；`make help` 列出 Web 与 Desktop 对应的 Make target。完整表格见开发指南的「应用命令」一节。

面向 agent：请遵循 [AGENTS.md](AGENTS.md)。

## 引用

```bibtex
@misc{deepseek-harness2026,
  title={DeepSeek Harness: Everything is a Plugin},
  author={DeepSeek-AI},
  year={2026},
  publisher={GitHub},
  howpublished={\url{https://github.com/deepseek-ai/deepseek-harness}},
}
```

## 许可证

[MIT](LICENSE)

第三方依赖及其许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
