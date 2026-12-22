# What was measured

December 2026, one home internet line whose own speed changes several times over. Only comparisons made in turns, minutes apart, mean anything. This is not a benchmark.

## In short

- Splitting a file cures two things: a long way to the server and a speed limit per connection. Nothing else.
- People complain about broken downloads more than about slow ones. Resuming is worth more than speed.
- "N times faster" cannot be promised, only measured on a given link.

## Measurements

| What | One connection | Several |
|---|---|---|
| A private cloud in Germany, 17 GB | a browser, about 0.8 MB/s over the first 1.8 GB | 16: 3.4 MB/s, 1 h 23 min |
| The same cloud, short runs in turns, MiB/s | 0.46 and 0.69 | 4: 2.04 and 3.40; 16: 2.49 and 2.31 |
| archive.org, two separate measurements, MB/s | 0.13; 0.63 | 4: 0.36; 1.19. 8: 0.83; 2.62 |
| Hugging Face, GitHub, Docker, kernel.org | — | no gain, or too small to see |

- Four connections gave almost as much as sixteen.
- A short measurement flatters. The archive.org file measured at 2.62 MB/s really came at 0.7–0.8 MB/s on average: the line varies and the last parts are slow.

## Next to download managers

Apps such as Prism, Motrix and Gopeed split and resume as well, and an agent does not beat them on speed. An app is handier in the browser: one click, your sign-in is picked up, there is a queue. An agent is better when you need to know why something is slow, find the direct link, or do something with the file right away.
