# badweather

**一个故意出错的本地大模型 API。让你的 agent 对着它跑一遍，看看流断在半路时会发生什么。**

[English](README.md) | 简体中文 | [完整的表](https://huaflower2004.github.io/badweather/)

[![CI](https://github.com/HuaFlower2004/badweather/actions/workflows/ci.yml/badge.svg)](https://github.com/HuaFlower2004/badweather/actions/workflows/ci.yml)
[![Python 3.10 以上](https://img.shields.io/badge/python-3.10%20or%20later-blue)](pyproject.toml)
[![许可证：MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

<a href="https://huaflower2004.github.io/badweather/"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/table-dark.svg">
  <img src="docs/assets/table-light.svg" alt="一张表：18 个程序，10 种故障。“流直接结束”那一列有 9 个红格子。">
</picture></a>

底层 API 出错时，17 个常用的大模型库在默认设置下各会怎样？一共测了 33 种情况，图里是其中 10 种。绿色是结果正确，或者报错清楚；红色是出了错，而且没人会发现。[完整的表](https://huaflower2004.github.io/badweather/)里每一格都能点开：当时发了哪些字节，程序打印了什么，库里哪一行代码决定了这个结果，加几行什么代码就能避免。

- **半个答案常常被当成整个答案。** 模型本来要说“可以删，但先把 Zoë 的照片拷出来”。流在第一句之后就结束了，没有报错，也没有每个完整的流末尾都有的那个标记。18 个程序里有 9 个就这样把“可以删”交了出去，其中包括用 [OpenAI](https://huaflower2004.github.io/badweather/#openai-python/cut-stream) 和 [Anthropic](https://huaflower2004.github.io/badweather/#anthropic-python/cut-stream) 官方 SDK 写的。
- **半个工具调用也会被执行。** token 上限正好落在 `{"path": "/backups/2019"}` 中间。[LangChain](https://huaflower2004.github.io/badweather/#langchain/length-tool-stream) 把没写完的引号和括号补上，它的 agent 就对着 `/backups` 执行了 `delete_folder`。[LlamaIndex](https://huaflower2004.github.io/badweather/#llama-index/length-tool-stream) 执行时传进去的是 `None`。
- **API 的地址有影响。** 如果断掉的流来自 api.openai.com，LangChain [会报错](https://huaflower2004.github.io/badweather/#langchain/cut-tool-call)。同样的流换成从网关过来，它就不报，要删的又成了 `/backups`。
- **14 个 agent 里有 5 个停不下来。** 模型没完没了地调用同一个工具，一分钟后它们还在继续。这一分钟里，[Anthropic 的 tool runner](https://huaflower2004.github.io/badweather/#anthropic-node/tool-loop) 发了 4,000 多个请求。
- **一个工具可能执行两次。** 连续三次报错之后，[CrewAI](https://huaflower2004.github.io/badweather/#crewai/outage-after-tool) 会把整个任务从头再来，已经执行过的工具也再执行一次。

也有全都做对的事：注释行、CR LF 换行、一个字符被切成两半、没人认识的事件，这些少见但合法的流，17 个库都读对了。

## 快速开始

```sh
uvx badweather run -- python my_agent.py
```

badweather 还没有上 PyPI。在那之前，把 `uvx badweather` 换成 `uvx --from git+https://github.com/HuaFlower2004/badweather badweather`，或者用 `pip install git+https://github.com/HuaFlower2004/badweather` 安装。需要 Python 3.10 以上，没有依赖。

它先在一切正常的时候运行你的程序，记下正确的输出，再让每种故障在每个回答上各发生一次。不需要模型，不需要 key，也不联网。只要程序从 `OPENAI_BASE_URL` 或 `ANTHROPIC_BASE_URL` 读取 API 地址，就不用改代码。官方 SDK 是这样，表里的库也都是这样。

下面用它跑了[一个 60 行的 agent](examples/agent.py)，里面只用了 `openai` 这个包：

![examples/agent.py 的报告：rate-limit 和 outage 没问题，stall 一直在等，cut-stream、length 和 tool-loop 出了错却没有任何提示。](docs/assets/report.svg)

`--action` 说明输出里哪些行代表“真的做了一件事”。有了它，才能分清是工具带着错误的参数执行了，还是别的什么输出不对。只要有一种故障出了错又没有任何提示，退出码就是 1，可以直接放进 CI。

## 换成你自己的工具

自带的对话里只有一个问题、一个任务和一个工具 `delete_folder`。要用自己的 prompt 和工具，先录一次真实的运行：

```sh
uvx badweather record -- python my_agent.py   # 用你的 key，访问真实的 API
uvx badweather run -- python my_agent.py      # 同一段对话，换着花样出错
```

录音是 `.badweather/` 里的一个 JSON 文件。key 从来不会写进去，但 prompt 和回答会，提交到仓库之前先看一眼。

## 用在测试里，或者手动启动

装好之后就有一个 pytest fixture：

```python
def test_half_an_answer_is_an_error(bad_weather):
    bad_weather("cut-stream")
    with pytest.raises(IncompleteAnswer):
        ask("Can I delete the backup from 2019?")
```

`serve` 只启动 API，程序用什么语言写都行：

```console
$ badweather serve cut-stream --port 8080
cut-stream: Half of the answer, then a correct end of the HTTP body (the last chunk). What is missing is `[DONE]`, `response.completed` or `message_stop`.

export OPENAI_BASE_URL=http://127.0.0.1:8080/v1
export OPENAI_API_BASE=http://127.0.0.1:8080/v1
export ANTHROPIC_BASE_URL=http://127.0.0.1:8080

Any key will do. Ctrl-C stops the server.
```

## 有哪些故障

| 什么时候 | 故障 |
|---|---|
| 没等到回答 | `rate-limit` `rate-limit-long` `overloaded` `outage` `down` `bad-key` `too-long` `reset` `silence` `html-page` |
| 流到一半 | `error-in-stream` `cut-stream` `reset-stream` `stall` `only-pings` |
| 回答本身有问题 | `length` `filtered` `empty` `new-finish-reason` |
| 工具调用 | `bad-json` `unknown-tool` `missing-argument` `tool-loop` |
| 少见但合法 | `crlf` `comments` `split-character` `line-separator` `extra-event` `no-usage` |

三种接口都能用：OpenAI chat completions、OpenAI responses 和 Anthropic messages。在某个接口里不可能发生的故障会自动跳过，比如 responses 接口没有 finish reason。`badweather list cut-stream` 会说明它发送哪些字节、现实中在哪里出现过、好的客户端应该怎么做。

## 原理

一种故障就是一个函数，拿到正常的回答，给出实际要发送的东西：

```python
def cut_stream(turn: Turn) -> Steps:
    """Half of the answer, then a correct end of the HTTP body (the last chunk). What is missing is
    `[DONE]`, `response.completed` or `message_stop`."""
    yield from turn.first_half()
    yield Send(LAST_CHUNK)
```

服务器直接把这些步骤写到 socket 上。换成 web 框架，字节怎么分包、连接怎么结束就由框架说了算，而这里要测的恰好是这两件事：`cut-stream` 规规矩矩地结束响应，`reset-stream` 用 RST 掐断连接。整个过程不靠随机数，连 id 都是由请求算出来的，所以每次运行都能逐字节重现。

判断只看从外面看得到的东西：退出码、输出、程序是不是还在跑。报错里说清了问题，才算清楚。结果不对，又没有异常、没有警告、日志里也没有多出来的行，就是红色。规则写在 [`verdict.py`](src/badweather/verdict.py) 里，对你的程序和对表里的库是同一套。

## 这张表是怎么测的

每一格都是一个小程序的一次真实运行，程序照着这个库自己的 quick start 写。程序、输出和原因都在 [`crashtest/`](crashtest/README.md) 里，一条命令就能重跑一格：

```sh
git clone https://github.com/HuaFlower2004/badweather && cd badweather
uv run python -m crashtest langchain length-tool-stream --bytes
```

- 程序访问的是官方地址，由环境变量里的代理引到本地服务器。如果直接用本地地址，有些库会少检查一些东西，表就会冤枉它们。
- 每个红格子都附有源码链接，指向起决定作用的那一行，还有几行能补救的代码。25 个红格子加上这些代码后都重测过，没有一个还是红的。
- 这不是排名。不少红格子来自写在文档里的设计，比如 OpenAI 的指南就说，要由你自己检查最后一个事件有没有到。如果哪一格对某个库不公平，请[提 issue](https://github.com/HuaFlower2004/badweather/issues)。

CI 每周用最新版本把整张表重测一遍，并更新页面。

## 其他工具

- [ChaosLLM](https://github.com/elijaharasavilli/chaosllm) 给整个应用打分，并给出建议。它还能让 MCP server、网页工具和文档检索出错，支持 Gemini，也有[一张自己的表，测了七个 agent 框架](https://github.com/elijaharasavilli/chaosllm/blob/main/case-studies/frameworks.md)。
- [AIMock](https://github.com/CopilotKit/aimock) 模拟的 API 多得多，从图像到向量数据库都有，适合支撑整套测试，也能按比例出错。
- [llmposter](https://github.com/SkillDoAI/llmposter) 是单个 Rust 可执行文件，按预先写好的内容回答，可以用种子控制随机故障。
- [AgentBreak](https://github.com/mnvsk97/agentbreak) 测整个 agent，包括被投毒的工具和 prompt 注入。
- [errorworks](https://github.com/dta-au/errorworks) 按设定的错误率出错，适合压流水线，还包括网页、对象存储和邮件。

badweather 做的事比它们少：把一种故障放在一个确定的位置，精确到包，然后告诉你结果怎样。需要随机故障、压力测试、安全测试或者假工具，请用上面这些。

## 局限

- 它只看程序打印了什么。要测 web 应用，得先写一个小脚本，发一个请求，再把回复打印出来。
- `run`、`serve` 和 fixture 会把 API 换成 127.0.0.1。有的库对官方地址检查得更严，在这里就没那么严。LangChain 加上 `require_finish_signal=True`，就能对所有地址做同样的检查。
- 没有 Gemini 接口、WebSocket 和 HTTP/2。不是向模型提问的请求（比如 embeddings）用录音里的内容回复，录音里没有就返回 404。
- 表里每格只跑一次，在 Windows 11 上。报错有没有说清问题，是按一张词表判断的，词表在 [`failures.py`](src/badweather/failures.py) 里可以看到。

## 参与

少了一种真实发生过的故障，某一格测错了，或者想加一个库，请看 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

[MIT](LICENSE)
