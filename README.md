# KLIMATE · Your opening repertoire

Enter a Chess.com or Lichess username. KLIMATE reads up to a year of your public games, finds your three main
openings as White and as Black, checks your first moves with Stockfish, and gives you:

- **Repertoire**: where each opening leaks points, the one move to fix (with why), and the line to learn.
- **Train**: spaced repetition of your own positions, fixes first; progress is kept in your browser.
- **Latest games**: every new game checked against your repertoire; positions you left go first in training.

Run locally (needs Stockfish; set `STOCKFISH_PATH`):

```
py -3.13 -m pip install -r requirements.txt
py -3.13 -m streamlit run app.py
py -3.13 -m pytest tests
```

Stockfish is installed on Streamlit Cloud from `packages.txt`. The optional AI coach needs `GEMINI_API_KEY`
(and optionally `GROQ_API_KEY`) in `.streamlit/secrets.toml`.
