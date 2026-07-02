# Halo 博客周报自动发布

这是一个 AstrBot 插件。它从 Halo 获取文章、瞬间和评论数据，生成周报，
可选择使用 AstrBot 已配置的大模型润色，再发布到 Halo 的“瞬间”插件。

## 功能

- 统计已发布文章、公开瞬间和可见评论的总数。
- 按北京时间、周一零点作为周起点计算本周新增数量。
- 固定模板与 AstrBot AI 润色可选，AI 不负责生成或修改统计数字。
- 支持预览、手动发布、Halo 连通性测试。
- 注册 `publish_blog_weekly_report` Tool，可由 AstrBot 未来计划调用。
- 用 Halo annotation 记录 ISO 周，默认阻止同一周重复发布。
- 发布操作仅允许 AstrBot 管理员触发。

## 前置条件

1. Halo 2.x 已安装并启用官方“瞬间”插件。
2. 建议在 Halo 创建一个专用机器人用户。
3. 在这个 Halo 用户的资料中设置需要展示的昵称和头像。
4. 为这个用户创建 `pat_` 开头的个人令牌，并授予读取文章、瞬间、评论及
   创建瞬间所需的最小权限。

瞬间模型只保存 `owner`，所以页面显示的作者昵称和头像来自 `halo_owner`
对应的 Halo 用户资料，不是由周报正文伪造。

## 配置

安装后在 AstrBot WebUI 的插件配置中填写：

- `halo_url`：Halo 站点地址，例如 `https://blog.example.com`。
- `halo_token`：Halo 个人令牌。
- `halo_owner`：发布瞬间所使用的 Halo 用户名。
- `report_author`：周报正文标题中显示的名称。
- `completed_items`：固定展示的完成事项。
- `moment_tags`：发布时附加的瞬间标签。
- `enable_ai`：是否默认使用 AstrBot AI 润色。
- `ai_provider`：指定模型；留空时使用触发会话当前的模型。
- `ai_failure_policy`：AI 失败时回退固定模板，或取消发布。

令牌属于敏感信息，请勿粘贴到聊天消息、日志或公开仓库。

## 指令

以下指令仅 AstrBot 管理员可以使用：

```text
/blog_report test
/blog_report preview
/blog_report preview true
/blog_report preview false
/blog_report publish
/blog_report publish true
/blog_report publish false
```

AI 参数含义：

- `default`：使用插件中的 `enable_ai` 配置。
- `true`：本次强制启用 AI。
- `false`：本次不使用 AI。

建议先执行 `/blog_report test`，然后用 `/blog_report preview` 检查内容，
最后再执行发布。

## 未来计划

插件向 AstrBot 注册了 `publish_blog_weekly_report` Tool。未来计划可以使用：

```text
调用 publish_blog_weekly_report，confirmed 使用 true，use_ai 使用 default，
生成并发布本周博客周报。
```

如需明确启用 AI：

```text
调用 publish_blog_weekly_report，confirmed 使用 true，use_ai 使用 true，
生成并发布本周博客周报。
```

Tool 的 `force` 参数只有在配置中启用 `allow_force_publish` 后才允许绕过重复
发布保护，建议保持关闭。

Tool 只接受明确要求立即发布的消息，并要求 `confirmed=true`。普通聊天、
询问发布方法和预览请求不会执行发布；普通指令不受这项检查影响。

## AI 安全边界

插件只向模型发送聚合统计和配置的完成事项，不发送 Halo 令牌。模型仅返回：

- 简短引言
- 本周观察
- 本周寄语
- 结尾

最终数字始终由程序使用 Halo API 的结果渲染。AI 返回内容如果包含数字、格式
错误或调用失败，会按照 `ai_failure_policy` 回退或取消。

## API

插件使用以下 Halo API：

```text
GET  /apis/content.halo.run/v1alpha1/posts
GET  /apis/moment.halo.run/v1alpha1/moments
GET  /apis/content.halo.run/v1alpha1/comments
POST /apis/moment.halo.run/v1alpha1/moments
```

## 开发验证

```powershell
python -m py_compile main.py blog_report.py halo_client.py
python -m unittest discover -s tests -v
```

## License

AGPL-3.0。
