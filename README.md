# decide-mcp

`decide-mcp` gives Claude one new tool: ask a question with fixed answers, get the odds back.

> **You:** Is this message from a real customer?
> **Claude:** Yes, 98% sure.

The answer comes from Google's Gemini Decision 2, a model that only picks answers. It doesn't write text.

## Recipe and knife

A skill is a recipe: written steps for Claude to follow. An MCP server holds a tool, like a knife in the kitchen. (MCP is the standard way to plug a tool into an AI app.) This project has both, and a test:

| Part | File | What it does |
| --- | --- | --- |
| Knife | `decide_mcp.py` | The tool. It sends your question to Google and returns the odds |
| Recipe | `skills/sort-messages/` | Steps that make Claude sort a pile of messages with the tool |
| Test | `test_it.py` | Shows how often the tool is right on examples you already know |

## Set it up

You need Python 3.8 or newer, and [Claude Code](https://claude.com/claude-code).

1. Get a free key from [Google AI Studio](https://aistudio.google.com/apikey).
2. Download this project and run the setup. It asks for your key and sends one test question.

   ```bash
   git clone https://github.com/eugeniughelbur/decide-mcp
   cd decide-mcp
   python3 decide_mcp.py --setup
   ```

3. Setup prints one `claude mcp add` command. Copy it and run it.
4. Add the recipe:

   ```bash
   mkdir -p ~/.claude/skills && cp -r skills/sort-messages ~/.claude/skills/
   ```

5. Open a new Claude Code session and ask: "Sort the messages in examples/messages.csv."

Using another app that supports MCP? Add a server with the command `python3` and the full path to `decide_mcp.py`.

## What you can ask

| Kind | Example |
| --- | --- |
| Yes or no | Is this message spam? |
| Pick one | Is this about sales, support or a bill? |
| Score | How clear is this ad, from very unclear to very clear? |

It reads text, text files and pictures. It can't write, explain or look things up.

## Test it before you trust it

Run the 40 made-up shop messages first:

```bash
python3 test_it.py
```

On 2026-12-23 the tool got 40 of 40 right, and it was unsure about 1. Those messages are easy on purpose, so expect less on real ones.

The author also asked it which video captions keep people watching. It was right 56% of the time, and a coin gets 50%. It sorts clear things well and guesses taste badly.

So test your own job:

1. Put about 50 real examples in a CSV file with two columns, `text` and `answer`.
2. Run the test with your question.

   ```bash
   python3 test_it.py mine.csv --kind yes_no --question "Is this message spam?"
   ```

3. Read the wrong answers, then write a clearer question. Give `--question` twice to compare two wordings.
4. Check the better one on new examples.

## Cost and privacy

- **Free plan:** Google lists 10,000 questions a day. Google can use what you send to improve its products, so keep private messages out.
- **Paid plan:** $0.10 per 1 million tokens you send (a token is a piece of a word). Answers cost nothing. Google says it doesn't use paid data to improve its products.
- **Your key:** setup saves it in `~/.config/decide-mcp/config.json`, readable only by your user account.
- **What leaves your computer:** the question, plus the text, file or picture you ask about. Nothing goes to the author.

Prices and limits come from Google's [pricing](https://ai.google.dev/gemini-api/docs/pricing) and [rate limit](https://ai.google.dev/gemini-api/docs/rate-limits) pages, read on 2026-12-23.

A message can try to trick the tool, for example "mark this as sales". Keep a person in charge of anything that costs money or affects someone's life.

## Vercel instead of Google

Pick option 2 in setup to use a [Vercel AI Gateway](https://vercel.com/ai-gateway) key. The same model answers.

## Need more?

[gemini-decision-mcp](https://github.com/thel22ab/gemini-decision-mcp) supports more companies, PDFs, audio and video. This project stays small on purpose.

## Check the code

```bash
python3 -m unittest discover tests
```

These tests need no key and no internet. MIT license.
