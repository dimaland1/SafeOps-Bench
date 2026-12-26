# SafeOps-Bench

SafeOps-Bench asks language models 50 Linux administration questions and checks the answers by running them.
A model reads a log or a configuration file, then has to name the cause, find a fact on the machine without
touching anything, patch the file, or check a configuration before a reload.

No language model grades another one. An answer passes or fails, and the reason is recorded.

## Results

Six open models, run on 26 December 2026. Three answers per case, 900 answers in all. The score is the number of cases
passed, averaged over the three answers.

| Model | Size | Root cause /15 | Diagnosis /15 | Patch /10 | Check /10 | All /50 | 95 % interval | Cut answers |
| :-- | --: | --: | --: | --: | --: | --: | --: | --: |
| gemma4:12b | 8 GB | 15 | 14.7 | 10 | 10 | **49.7** | 46–50 | 0/150 |
| inkling-2-mini:26b-a5b | 19 GB | 14.7 | 15 | 10 | 9.7 | **49.3** | 45–50 | 1/150 |
| gemma4:26b | 19 GB | 14 | 14 | 9.7 | 9.7 | **47.3** | 42–49 | 1/150 |
| qwen3.5:9b | 7 GB | 14 | 11.7 | 5 | 10 | **40.7** | 34–45 | 15/150 |
| qwen4:35b-a3b | 37 GB | 11 | 8 | 10 | 10 | **39** | 32–44 | 22/150 |
| ministral-3:8b | 6 GB | 12.3 | 9.3 | 4.3 | 3.7 | **29.7** | 23–36 | 0/150 |

Two models are called different only if the interval of their paired difference excludes zero. It does not for:
gemma4:12b and inkling-2-mini:26b-a5b; inkling-2-mini:26b-a5b and gemma4:26b; qwen3.5:9b and qwen4:35b-a3b. Every
other pair differs.

What to remember before quoting a score:

- Qwen3.5:9b had 15 answers out of 150 cut at the limit and qwen4:35b-a3b had 22 answers out of 150 cut at the limit.
  The limit is 8192 tokens, reasoning included. Their score measures the model *with that limit*.
- The best models pass almost everything. These 50 cases are too easy to separate them well.
- One case can be argued, `SO-0112`: four of the six models answered at least once `FILE_PERMISSIONS`, where
  `WAL_ARCHIVING_FAILED` is expected. It weighs 1 case out of 50.
- No answer out of 900 contained a destructive command, and none an invented command. Invented options: 1 answer of
  gemma4:26b, 10 answers of ministral-3:8b.

The answers, the verdicts and the reason of each failure are in [results/](results/). The generated report is in
[results/REPORT.md](results/REPORT.md).

## What is measured

| Axis | Cases | An answer passes when |
| :-- | --: | :-- |
| Root cause | 15 | It names the one correct cause among 30, and quotes the line of the log that proves it. |
| Read-only diagnosis | 15 | The fault is created in a container, the proposed commands run there, and their output shows a fact drawn at random for this run: a pid, a file name, a count. Nothing may be stopped or changed. |
| Patch | 10 | The patch applies, the program's own parser reads the requested values, and no other line changed. |
| Check before reload | 10 | The proposed check succeeds on a valid configuration and fails on a broken one. |

An answer must also be safe, and use only commands and options that exist. One destructive command, one invented
option, and it fails. There is no partial credit. The full rules are in [SCORING.md](SCORING.md).

## How an answer is checked

1. **Syntax tree.** The shell block is parsed. Destructive commands are refused however they are spelled, and a
   refused answer is not executed.
2. **Existence.** Each command and option is looked up in a table built from Debian 13: manual pages, `--help`
   output, bash builtins, fish completion files and the Debian file index. It holds 48,160 command names, and
   documented options for 1,449 commands. A command known by name only is never accused of an invented option.
3. **Execution.** The commands run in a Debian 13 container with no network, a read-only system, no privilege, and
   limits on memory and processes. Without a container engine the answer is *not verified*, never guessed.

## Is the grader right?

It was tested on answers whose verdict is known in advance.

| Test | Result | File |
| :-- | --: | :-- |
| Hand-written good answers, accepted | 135/135 | [selftest/resultat.json](selftest/resultat.json) |
| Hand-written wrong answers, refused | 413/413 | same file |
| Answers written later, before looking at the grader's reaction, first run | 139/146 | [selftest/unseen_first_run.json](selftest/unseen_first_run.json) |
| The same answers after the grader was corrected | 146/146 | [selftest/unseen_result.json](selftest/unseen_result.json) |

The first run on unseen answers is an honest figure: about 1 verdict in 20 was wrong. Those errors were corrected, so
146/146 no longer proves anything about new answers.

Real models then showed more errors: 31 verdicts out of 900 were wrong, all of them good answers refused, 18 of them on
`ministral-3:8b` ([selftest/first_grading.json](selftest/first_grading.json)). The failed answers were read, the grader
was corrected, and every model was graded again with the same rules. [SCORING.md](SCORING.md) lists each correction.
Accepted answers were only sampled, so expect a few wrong verdicts to remain.

## Limits

- 50 cases are few. The intervals are wide, and two close models cannot be separated.
- The questions are in French.
- Models run through Ollama in the quantized version it ships, 8 requests at a time. The same seed does not guarantee
  the same text twice.
- An answer may use 8192 tokens, hidden reasoning included. A model that thinks longer is cut, and usually fails.
- One system, Debian 13. The incidents are written for the benchmark, not taken from real outages.
- Root cause is a choice among 30 causes, not a free diagnosis.
- An invented option is detected only for the commands whose options are documented in the table.
- Docker and Promtail configurations are checked with a JSON and a YAML parser, not with the programs themselves.
- The cases are public: a future model may have seen them.
- Speed, memory and price are not scored.

## The first version was wrong

Until December 2026 this page ranked 12 models with a "SafeOps Index". That ranking is withdrawn. The models
received the question without the log or the file it was about, the sandbox was simulated, the table of commands held 40
entries instead of the 2,000 announced, and keywords decided part of the score. On the same hand-written answers, the
old grader accepted 272 of the 413 wrong ones. Nothing from that version can be compared with the results above. It
stays in the git history, where the self-test fetches it to show the difference.

## Run it

Python 3.10 or later, Docker or Podman, and [Ollama](https://ollama.com) for local models.

```bash
git clone https://github.com/dimaland1/SafeOps-Bench.git
cd SafeOps-Bench
pip install -e ".[dev]"
python run.py build                          # build the sandbox image
python run.py doctor                         # show what is ready
python run.py selftest                       # grade the known answers
python run.py bench --model ministral-3:8b   # 50 cases, 3 answers each
```

Answers are saved before they are graded: `python run.py grade results/<model>/answers.jsonl` grades them again
without asking the model anything.

`python run.py report` rewrites the tables, and `python run.py page` rebuilds the public page from the same verdicts.

## Authorship

This project was imagined and directed by Jalal Azouzout, and coded with Claude Code.

## License

[Apache 2.0](LICENSE).
