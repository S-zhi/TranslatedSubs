# 整目录安装与发布门禁

先按 [README](../README.md) 安装媒体环境。以下只验证了 Linux 临时目录复制和 Python 脚本调用。各客户端的正式路径、版本、发现和计时均待实机验证。按目标版本官方文档确定用户或项目级 SKILLS_ROOT，不使用系统内置目录。

| 客户端 | 安装和实测要求 | 状态 |
| --- | --- | --- |
| Codex | 确认用户 Skill 根目录或受支持的安装器，复制后重载，检查名称匹配、读图和 Shell | 待验证 |
| Claude Code | 确认个人或项目发现目录和权限，重载后以自然语言调用，检查图片和命令权限 | 待验证 |
| Grok Bot | 先确定具体产品和版本是否支持本地 SKILL.md、文件、图片和 Shell，再按官方方式安装并调用 | 发布阻塞，待验证 |

从源码根目录执行，目标已存在时先核对更新方案，避免嵌套复制。

```bash
: "${SKILLS_ROOT:?请先指定已核实的安装目录}"
mkdir -p "$SKILLS_ROOT" &&
  test ! -e "$SKILLS_ROOT/full-frame-translate" &&
  cp -R skills/full-frame-translate "$SKILLS_ROOT/"
```

每端登录并备好模型和小视频后单独计时。复制、重新加载发现、发出[首条请求](../examples/requests.md)、预检并启动 fetch 各预算 15 秒。记录系统、版本、实际路径、耗时、首条命令和结果。60 秒目标到成功调用为止。三个客户端都要通过，手动粘贴提示词不能替代发现验收。
