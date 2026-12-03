# skills

一个 magpie 可直接安装的技能库（skill library）。

每个技能是一个带 `SKILL.md` 的文件夹。magpie 的 Library → Skills 添加本仓库（`3072141364/skills`）后会自动探测全部技能，勾选即可分发到各个 agent。

## 目录结构

```
skills/
└── <skill-name>/
    ├── SKILL.md          # 技能定义（frontmatter + 指令正文）
    └── <helper scripts>  # 可选：辅助脚本/模板，与 SKILL.md 同级
```

## SKILL.md 格式

```markdown
---
name: <skill-name>
description: <一句话说明 + 何时激活，模型每轮都读它，触发条件写在这里>
---
# 标题

## 何时激活
…

## 使用步骤
…

## 输出格式
…

## 注意事项
…
```

- `name`：必需，只能含 ASCII 字母、数字、`_`、`-`，与文件夹名一致
- `description`：必需，写清楚"做什么 + 何时用"，这是模型触发技能的依据
- 可选 `disable-model-invocation: true`：仅允许用户手动 `/name` 调用
- 禁止在技能里写绝对路径、密钥等敏感信息——技能会同步到所有机器、所有 agent

## 新增一个技能

1. 复制 `skills/template-skill/` 为 `skills/<你的技能名>/`
2. 改 frontmatter 的 `name`（与文件夹同名）和 `description`
3. 写正文：何时激活 → 使用步骤 → 输出格式 → 注意事项
4. 需要脚本/模板就放进该技能自己的文件夹
5. 提交推送，装有本库的 magpie 会在 `auto-update` 时提示安装新技能

## 安装到 magpie

- App：Library → Skills → 添加 → 粘贴 `3072141364/skills`（或仓库链接）→ 勾选技能与 agent
- 更新：`magpie library skill update <name>` 手动拉取；`magpie library skill auto-update on` 自动跟随
- 删除上游技能：`magpie library skill rm --gone`

## 跨机器同步

本库是分发渠道。同一套技能+勾选状态跨机器同步用 magpie 自带的同步通道：

```sh
magpie webdav on <address>
magpie s3 on s3://<bucket>
magpie github on github://<owner>/<repo>
```
