# Embeddings app

A small command-line tool that turns text into an OpenAI embedding and shows the vector.

## Setup

```bash
cd vector-database/embeddings-app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then put your OpenAI API key in .env
```

## Usage

```bash
python embed.py "The quick brown fox"           # embed one piece of text
python embed.py                                 # interactive mode: type text, empty line quits
python embed.py "hello" --model large           # text-embedding-3-large (3072 values)
python embed.py "hello" --dimensions 256        # ask OpenAI for a shorter vector
python embed.py "hello" --full                  # print every value
python embed.py "hello" --json > vector.json    # JSON output for other programs
```

Example output:

```
Text:       'The quick brown fox'
Model:      text-embedding-3-small
Dimensions: 1536
Tokens:     4
Min / max:  -0.081234 / 0.093456
Mean:       -0.000512
Length:     1.000000  (OpenAI vectors are normalized to ~1.0)

Vector (first and last 8 values; use --full to see all):
   0.012345  -0.023456   0.034567  ...
  ... 1520 more values ...
  ...
```

(The numbers above are illustrative.)

## Models

| Option | Model | Default size |
|---|---|---|
| `small` (default) | `text-embedding-3-small` | 1536 |
| `large` | `text-embedding-3-large` | 3072 |

Both accept up to 8192 tokens of input and support `--dimensions`.

## Tests

The tests are in `tests/`; run them from this folder. They use a fake OpenAI client, so they need no API key or network:

```bash
python -m unittest -v
```
