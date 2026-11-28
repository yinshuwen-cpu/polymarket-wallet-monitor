# Polymarket 钱包 24 小时买入监控

这个仓库通过 GitHub Actions 每 20 分钟检查一次以下钱包。

```text
0xfea31bc088000ff909be1dfd8d0e3f2c7ef2d227
```

当同一 Polymarket 市场、同一结果方向在滚动 24 小时内的 BUY 成交累计严格超过 10,000 美元时，系统向 GitHub Secret 中配置的两个邮箱发送一封告警邮件。邮箱地址不会出现在公共仓库源码中。

首次正式运行只记录当时已经超过阈值的市场作为基线，不发送历史告警。之后只有新的市场和方向首次突破阈值时才发送邮件。相同市场和方向只告警一次，告警状态只在 SMTP 服务器确认发送成功后更新。

## 1. 创建 GitHub 仓库

在 GitHub 新建一个公共仓库，例如 `polymarket-wallet-monitor`。公共仓库的标准 GitHub-hosted runner 不消耗私人仓库的免费 Actions 分钟额度。

将本项目中的全部文件上传到仓库根目录。必须保留 `.github/workflows/monitor.yml` 目录结构。

## 2. 开启 QQ 邮箱 SMTP

选择一个 QQ 邮箱作为发件邮箱。登录该邮箱网页版，在邮箱设置中开启 SMTP 服务并生成授权码。授权码用于登录 SMTP，不是 QQ 登录密码。

默认 SMTP 配置为 `smtp.qq.com` 和 TLS 端口 `465`。

## 3. 创建 GitHub Actions Secrets

打开仓库的 **Settings → Secrets and variables → Actions → New repository secret**，创建以下三个必需密钥。

| Secret | 内容 |
|---|---|
| `SMTP_USER` | 发件 QQ 邮箱完整地址，例如 `your-account@qq.com` |
| `SMTP_PASSWORD` | QQ 邮箱生成的 SMTP 授权码 |
| `ALERT_RECIPIENTS` | 两个收件地址，用英文逗号分隔，例如 `first@qq.com,second@qq.com` |

以下密钥通常不需要创建。只有使用其他邮件服务时才设置。

| Secret | 默认值 |
|---|---|
| `SMTP_HOST` | `smtp.qq.com` |
| `SMTP_PORT` | `465` |
| `SMTP_FROM` | 与 `SMTP_USER` 相同 |

## 4. 允许工作流保存告警状态

打开 **Settings → Actions → General → Workflow permissions**，选择 **Read and write permissions** 并保存。

工作流只会提交 `state/alerts.json`。该文件记录已经成功发送的市场和方向，防止重复邮件。

## 5. 先执行无邮件测试

打开仓库的 **Actions → Polymarket wallet monitor → Run workflow**。

第一次保留 `dry_run = true`。运行成功后，在 **Check wallet activity** 日志中可以看到统计窗口和符合条件的市场，但不会发送邮件或修改状态。

## 6. 执行真实邮件测试

再次选择 **Run workflow**，将 `dry_run` 改成 `false`。首次正式运行会建立当前命中的基线且不发邮件。基线建立后，只有新的市场和方向首次突破阈值时，两个收件邮箱才会收到同一封邮件。没有新命中时不会发送邮件。

之后工作流会在每小时的第 7、27、47 分钟自动运行。GitHub 定时任务使用 UTC，但这个表达式每 20 分钟执行一次，不受时区影响。

## 本地验证

项目只使用 Python 标准库，不需要安装依赖。

```powershell
py -m unittest discover -s tests -v
py wallet_monitor.py --hours 24 --dry-run
```

发送邮件前在当前 PowerShell 窗口设置临时环境变量。

```powershell
$env:SMTP_USER = "your-account@qq.com"
$env:SMTP_PASSWORD = "QQ邮箱SMTP授权码"
$env:ALERT_RECIPIENTS = "first@qq.com,second@qq.com"
py wallet_monitor.py --hours 24 --email
```

不要把授权码写进代码、README 或 `state/alerts.json`。

## 运行规则

- 数据源使用公开的 Polymarket Data API `https://data-api.polymarket.com/v2/activity`。
- 只累计 `TRADE` 类型的 `BUY` 成交。
- 统计范围为每次执行前的完整 24 小时，结束边界不重复计入。
- 分组键为 `condition_id + token_id`，代表同一市场和同一结果方向。
- 金额恰好等于 10,000 美元不会告警，必须严格大于 10,000 美元。
- API 分页异常、数据格式异常或邮件发送失败都会让工作流失败，告警状态不会提前写入。

## 常见问题

**工作流没有自动运行**

确认文件位于默认分支的 `.github/workflows/monitor.yml`。GitHub 对公共仓库连续 60 天无活动的定时工作流可能自动停用，需要在 Actions 页面重新启用。

**邮件认证失败**

确认 `SMTP_PASSWORD` 是 QQ 邮箱生成的 SMTP 授权码。检查发件邮箱是否已经开启 SMTP 服务。

**状态提交失败**

确认 Workflow permissions 已设置为 Read and write permissions，并检查默认分支保护规则是否禁止 GitHub Actions 写入。

**没有收到邮件**

无新命中时程序会正常结束且不发邮件。先检查 Actions 日志里的“命中数量”，然后检查 QQ 邮箱垃圾箱和邮件拦截设置。
