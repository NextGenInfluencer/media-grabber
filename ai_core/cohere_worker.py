"""Transcribes one recording with Cohere Transcribe 2, in a process of its own.

It needs a newer transformers than other parts of the AI pack may use, so its libraries sit in their own folder and only
this process sees them. When it ends, the graphics card is free again. Everything is read from local files.

usage: cohere_worker.py <request.json>; the request names ``libraries``, ``model``, ``audio`` (16 kHz mono float32 .npy),
``language`` (a code or null) and ``result``, the file to write.
"""
import json
import os
import sys

RATE = 16000
PART_SECONDS = 240  # a longer recording goes through in parts, so that it fits on the graphics card
SEARCH_SECONDS = 20
GAP_SECONDS = 12  # a stretch this long without words is listened to once more
AGAIN_SECONDS = 30
AGAIN_BEFORE = 8  # it starts a little earlier then, in words that were heard
AGAIN_TOKENS = 160


def parts(samples):
    """Start and end of parts of up to ``PART_SECONDS``, cut where it is quietest."""
    import numpy as np
    start, longest, window = 0, PART_SECONDS * RATE, RATE // 5
    while samples.size - start > longest:
        first = start + longest - SEARCH_SECONDS * RATE
        zone = samples[first:start + longest]
        blocks = np.square(zone[:zone.size // window * window].reshape(-1, window)).mean(axis=1)
        end = first + int(blocks.argmin()) * window + window // 2
        yield start, end
        start = end
    yield start, samples.size


def gaps(words, samples):
    """Long stretches without words that are not quiet, in seconds.

    The model cuts a recording into pieces of about half a minute, and now and then writes nothing for a whole one.
    Cut in another place it hears the same words; where there is only music it stays silent again.
    """
    import numpy as np

    def level(start, end):
        part = samples[int(start * RATE):int(end * RATE)]
        return float(np.sqrt(np.mean(np.square(part)))) if part.size else 0.0
    found, moment = [], 0.0
    for start, end in [(word['start'], word['end']) for word in words] + [(samples.size / RATE,) * 2]:
        if start - moment >= GAP_SECONDS:
            found.append((moment, start))
        moment = max(moment, end)
    usual = level(0, samples.size / RATE)
    return [(start, end) for start, end in found if level(start, end) > usual * .3]


def fresh(found, heard, start, end):
    """The words of a second listening that belong in the gap, without the end of the words before it."""
    def plain(words):
        return [''.join(filter(str.isalnum, word['word'].lower())) for word in words]
    inside = [word for word in found if word['start'] >= start and word['end'] <= end]
    before = plain([word for word in heard if word['end'] <= start][-6:])
    for count in range(min(len(before), len(inside)), 0, -1):
        if inside[count - 1]['start'] < start + 3 and plain(inside[:count]) == before[-count:]:
            return inside[count:]
    return inside


def windows(start, end):
    """The pieces in which a gap is listened to again."""
    moment = max(0.0, start - AGAIN_BEFORE)
    while end - moment > 2:
        yield moment, min(end, moment + AGAIN_SECONDS)
        moment += AGAIN_SECONDS


def main(request):
    # The folder of this file holds modules with everyday names, such as "models", that no library may pick up. It is not
    # always the first in the list: in the Python that the installer brings, the first one is Python's own library.
    here = os.path.normcase(os.path.dirname(os.path.abspath(__file__)))
    sys.path[:] = [request['libraries'], *(folder for folder in sys.path if os.path.normcase(os.path.abspath(folder)) != here)]
    os.environ.update(HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', USE_HUB_KERNELS='OFF', TRANSFORMERS_VERBOSITY='error')
    import numpy as np
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
    samples = np.load(request['audio'], allow_pickle=False)
    processor = AutoProcessor.from_pretrained(request['model'], local_files_only=True)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(request['model'], local_files_only=True, use_safetensors=True,
                                                      dtype=torch.float16).to('cuda')

    def listen(start, end, **limits):
        inputs = processor.apply_transcription_request(samples[start:end], language=request['language']).to(model.device, dtype=model.dtype)
        with torch.inference_mode():
            output = model.generate(**inputs, return_alignment_logits=True, **limits)
        if limits and output.sequences.shape[-1] >= limits['max_new_tokens']:
            return []  # it repeats itself
        texts = processor.decode(output.sequences, skip_special_tokens=True)
        timed = processor.align_word_timestamps(texts, output.alignment_logits, inputs['attention_mask'],
                                                language=request['language'] or 'en', audio_chunk_index=inputs['audio_chunk_index'])[0]
        return [{'word': item['text'], 'start': float(item['timestamp'][0]) + start / RATE, 'end': float(item['timestamp'][1]) + start / RATE}
                for item in timed['chunks']]
    words = [word for start, end in parts(samples) for word in listen(start, end)]
    for first, last in gaps(words, samples):
        for start, end in windows(first, last):
            words += fresh(listen(int(start * RATE), int(end * RATE), max_new_tokens=AGAIN_TOKENS), words, first, last)
    words.sort(key=lambda word: word['start'])
    with open(request['result'], 'w', encoding='utf-8') as result:
        json.dump(words, result, ensure_ascii=False)


if __name__ == '__main__':
    with open(sys.argv[1], encoding='utf-8') as source:
        main(json.load(source))
