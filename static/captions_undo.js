/* Undo and Redo that are pressed while the app is still busy with the change before them. The presses wait, and run
 * one at a time and in their order as soon as the change is in the video. */
const CaptionUndo = (() => {
    'use strict';
    const SOON = 2000;   // milliseconds; after a longer job an undo would come as a surprise

    /** `blocked()` is 'change' while a change is going in, 'job' while the app works on something else, or ''.
     *  `step(redo)` takes one step, and `late()` says that Undo has to wait until the job is done. */
    function presses({blocked, step, late, wait = (work, time) => setTimeout(work, time), stop = timer => clearTimeout(timer)}) {
        let waiting = [], timer = null;
        const clear = () => {waiting = [];stop(timer);timer = null;};
        function look() {
            timer = null;
            if (!waiting.length) return;
            if (blocked() === 'job') {clear();late();}
            else timer = wait(look, SOON);   // a change is still going in: it ends by itself
        }
        /** Called whenever the app may be done. A step can start a change of its own, and then the next one waits for that. */
        function run() {
            while (waiting.length && !blocked()) step(waiting.shift());
            if (!waiting.length) clear();
        }
        function press(redo) {
            if (!blocked() && !waiting.length) {step(redo);return;}
            waiting.push(redo);
            if (timer === null) timer = wait(look, SOON);
        }
        return {press, run, clear, count: () => waiting.length};
    }
    return {presses, SOON};
})();
if (typeof module !== 'undefined') module.exports = CaptionUndo;
