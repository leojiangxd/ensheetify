# Example song

What the landing page's examples show: the first 19 bars of Bach's Prelude in C major, BWV 846, as Ensheetify arranged them at level 4. The files are the pipeline's own output, not corrected by hand.

The audio came from `tests/data/truth/piano/prelude-i-in-c-major-bwv-846-well-tempered-clavier-first-book.mscz`, played by MuseScore and rendered with `tests/data/piano.sf2` as `tests/test_accuracy.py` does, then cut just before beat 77, where the music returns to C (an earlier cut can come out in G major). Run it through the pipeline again to refresh the files once the arrangements improve.
