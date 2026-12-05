# astrbot_plugin_tarot_md

## 塔罗牌 Markdown 版

把「牌面图片 + 牌意解读 + 内联按钮」合成一条 QQ Markdown 消息发送，不依赖 astrbot_plugin_qqofficial_buttons 插件。

---

## 与 astrbot_plugin_tarot 的区别

本插件**不包含**牌库和图片，需要复用 `astrbot_plugin_tarot` 的 `tarot.json` 与 `resources` 图片目录。

它只负责「怎么发」：把牌面渲染成 Markdown 图文消息，并附带可点的内联按钮。原塔罗插件的牌阵数据和 78 张牌全部直接沿用。

---

## 使用方法

| 指令 | 说明 |
| --- | --- |
| `/塔罗牌` | 抽一张牌，图片 + 牌意 + 按钮一起发 |
| `/塔罗牌阵 [关键词]` | 多牌牌阵占卜，按牌阵抽 3-8 张牌 |
| `/塔罗牌 帮助` | 查看指令说明 |
| `/塔罗牌阵 帮助` | 列出全部可用牌阵 |

### 示例

- `/塔罗牌`
- `/塔罗牌阵 情感`
- `/塔罗牌阵 事业`
- `/塔罗牌阵 圣三角牌阵`

### 关键词匹配

牌阵支持三类关键词，匹配不到时随机挑一个牌阵：

- **情感** — 爱情、感情、关系
- **事业** — 事业、工作、职业
- **未来** — 未来、发展、预测

也可以直接写牌阵名，例如 `圣三角牌阵`。

---

## 可用牌阵

共 15 种，来自原塔罗插件的 `tarot.json`：

圣三角牌阵、时间之流牌阵、四要素牌阵、五牌阵、吉普赛十字阵、马蹄牌阵、六芒星牌阵、平安扇牌阵、沙迪若之星牌阵、灵魂之旅牌阵、生命之树牌阵、星光指引牌阵、月光之路牌阵、梦境探索牌阵、智慧之门牌阵

---

## 消息按钮

抽牌后消息底部会带一排按钮，可直接继续操作：

- **再抽一张** — 重新抽一张牌
- **塔罗牌阵** — 切换到多牌牌阵
- **追问一句** — 填入输入框，方便补充提问

按钮可在配置里自由增删改。相同 `row` 的按钮排在同一行，最多 5 行、每行 5 个。

样式说明（QQ 实际只有 4 档）：

| 配置值 | 实际效果 |
| --- | --- |
| `primary` | 蓝底白字 |
| `success` | 蓝色描边 |
| `default` | 灰色描边 |
| `danger` | 白底红字 |

QQ 没有绿色档位，`success` 不会显示成绿色。

---

## 配置项

| 配置 | 说明 | 默认值 |
| --- | --- | --- |
| `tarot_plugin_dir` | 塔罗牌资源目录，需含 `tarot.json` 和图片 | `/root/AstrBot/data/plugins/astrbot_plugin_tarot` |
| `resource_dir` | 图片资源子目录名 | `resources` |
| `image_width` | 牌面图片宽度（像素） | `300` |
| `image_height` | 牌面图片高度（像素） | `500` |
| `max_markdown_chars` | 正文长度上限 | `4500` |
| `buttons` | 消息按钮列表 | 见上 |

`tarot_plugin_dir` 路径不存在时会自动尝试已知的常见位置，所以换机器部署一般不用改。

`max_markdown_chars` 建议填 4000-4600。QQ Markdown 正文上限约 5KB，超长时只会截断解读文字，图片和牌名始终完整。

---

## 注意事项

- 需要先装好 `astrbot_plugin_tarot` 并准备好牌库与图片资源，否则抽牌会失败。
- 牌面图片是本地文件，发送前会先上传成临时素材，用完自动清理。
- 本插件走 QQ 官方 Markdown 消息和内联键盘，**仅支持 QQ 官方机器人（qq_official）**，NapCat 等 OneBot 平台无法使用。

---

### 只测试过QQofficial平台，其他平台可能会有错误。本插件采用ai编写，如有bug，本人计算机小白，一概不知。

### 以下是其余四个我写的插件

### https://github.com/yuweitk/astrbot_plugin_64gua

### https://github.com/yuweitk/astrbot_plugin_zhuge

### https://github.com/yuweitk/astrbot_plugin_zhanxing

### https://github.com/yuweitk/astrbot_plugin_runes
