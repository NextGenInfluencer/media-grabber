/* Timing validation ships with the editor to avoid mixed-version script loads. */
const CaptionTiming = (() => {
    function validate(cues, duration) {
        let previous=0;
        for(const c of [...cues].sort((a,b)=>a.start-b.start)) {
            if(!Number.isFinite(c.start)||!Number.isFinite(c.end)||c.start<0||c.end>duration||c.end<=c.start)
                throw Error('A caption must start before it ends and stay inside the video.');
            if(c.start<previous-.001)throw Error('Caption lines cannot overlap.');
            previous=c.end;
            let wordEnd=c.start;
            for(const w of c.words||[]) {
                if(!Number.isFinite(w.start)||!Number.isFinite(w.end)||w.start<wordEnd-.005||w.end>c.end+.005||w.end<=w.start)
                    throw Error('Word timings must run forwards, stay inside the line, and not overlap.');
                wordEnd=w.end;
            }
        }
    }
    function visualizerBars(peaks, duration, timeSec, width, height, style={}) {
        const rint = val => Math.floor(val + 0.5);
        const mode = style.visualizer_style || 'spectrum';
        const pos = style.visualizer_position || 'bottom';
        const visH = Number(style.visualizer_height ?? 18);
        const sens = Number(style.visualizer_sensitivity ?? 1.0);
        const count = mode === 'spectrum' ? 36 : mode === 'mirror' ? 40 : mode === 'pulse' ? 32 : 48;
        const pts = (Array.isArray(peaks) && peaks.length > 0) ? peaks : Array(64).fill(0.25);
        const n = pts.length;
        let maxP = 0.01;
        for (const p of pts) if (Number(p) > maxP) maxP = Number(p);
        const dur = Math.max(0.1, Number(duration || 1.0));
        const t = Math.max(0.0, Math.min(dur, Number(timeSec || 0)));
        const center = (t / dur) * (n - 1);
        const bandH = height * (visH / 100.0);
        const startX = width * 0.06;
        const usableW = width * 0.88;
        const stepX = usableW / count;
        const barW = Math.max(2.0, stepX * ((mode === 'spectrum' || mode === 'mirror') ? 0.65 : mode === 'pulse' ? 0.58 : 0.75));
        const rects = [];
        for (let i = 0; i < count; i++) {
            let level;
            if (mode === 'spectrum' || mode === 'mirror') {
                const idx0 = Math.max(0, Math.min(n - 1, rint(center)));
                const idx1 = Math.max(0, Math.min(n - 1, rint(center + (i - count / 2.0) * 0.5)));
                const idx2 = Math.max(0, Math.min(n - 1, rint(center + ((i % 7) - 3) * 1.5)));
                const p0 = Number(pts[idx0]) / maxP;
                const p1 = Number(pts[idx1]) / maxP;
                const p2 = Number(pts[idx2]) / maxP;
                const u = i / Math.max(1, count - 1);
                const arch = 0.55 + 0.45 * Math.sin(u * Math.PI);
                const ripple = 0.72 + 0.28 * Math.sin(t * (7.0 + (i % 5) * 1.3) + i * 0.65);
                const raw = (0.5 * p0 + 0.3 * p1 + 0.2 * p2) * arch * ripple * sens;
                level = p0 < 0.005 ? 0.04 : Math.min(1.0, Math.max(0.04, Math.sqrt(Math.max(0.0, raw))));
            } else if (mode === 'pulse') {
                const dist = Math.abs((i - (count - 1) / 2.0) / Math.max(1.0, (count - 1) / 2.0));
                const idx0 = Math.max(0, Math.min(n - 1, rint(center)));
                const idxD = Math.max(0, Math.min(n - 1, rint(center - dist * 4.0)));
                const p0 = Number(pts[idx0]) / maxP;
                const pd = Number(pts[idxD]) / maxP;
                const envelope = Math.pow(Math.max(0.0, 1.0 - dist * 0.82), 1.35);
                const pulseWave = 0.75 + 0.25 * Math.cos(t * 9.5 - dist * 4.2);
                const raw = (0.6 * p0 + 0.4 * pd) * envelope * pulseWave * sens;
                level = p0 < 0.005 ? 0.04 : Math.min(1.0, Math.max(0.04, Math.sqrt(Math.max(0.0, raw))));
            } else {
                const span = Math.max(8.0, n * 0.04);
                const offset = ((i / Math.max(1, count - 1)) - 0.5) * span;
                const idx = Math.max(0, Math.min(n - 1, rint(center + offset)));
                const p = Number(pts[idx]) / maxP;
                const waveMod = 0.8 + 0.2 * Math.cos(t * 8.0 + i * 0.4);
                const raw = p * waveMod * sens;
                level = p < 0.005 ? 0.04 : Math.min(1.0, Math.max(0.04, Math.sqrt(Math.max(0.0, raw))));
            }
            const x1 = rint(startX + i * stepX);
            const x2 = rint(x1 + barW);
            if (mode === 'mirror') {
                const midY = pos === 'bottom' ? (height - bandH * 0.5 - height * 0.02) : pos === 'top' ? (bandH * 0.5 + height * 0.02) : (height * 0.5);
                const gap = Math.max(2.0, bandH * 0.06);
                const halfH = Math.max(2.0, level * (bandH * 0.46));
                const uy1 = rint(midY - gap - halfH);
                const uy2 = Math.max(uy1 + 1, rint(midY - gap));
                const ly1 = rint(midY + gap);
                const ly2 = Math.max(ly1 + 1, rint(midY + gap + halfH * 0.75));
                rects.push([x1, uy1, x2, uy2], [x1, ly1, x2, ly2]);
                continue;
            }
            const bh = Math.max(2.0, level * bandH);
            let y1, y2;
            if (mode === 'waveform' || mode === 'pulse' || pos === 'center') {
                const midY = pos === 'bottom' ? (height - bandH * 0.5 - height * 0.02) : pos === 'top' ? (bandH * 0.5 + height * 0.02) : (height * 0.5);
                y1 = rint(midY - bh * 0.5);
                y2 = Math.max(y1 + 1, rint(midY + bh * 0.5));
            } else if (pos === 'top') {
                y1 = 0;
                y2 = rint(bh);
            } else {
                y1 = rint(height - bh);
                y2 = rint(height);
            }
            rects.push([x1, y1, x2, y2]);
        }
        return rects;
    }
    function detectBeats(peaks, duration) {
        if (!Array.isArray(peaks) || peaks.length < 8 || !(duration > 0)) return [];
        const n = peaks.length;
        let maxP = 0.01;
        for (const p of peaks) if (Number(p) > maxP) maxP = Number(p);
        const win = Math.max(3, Math.round(n / Math.max(4, duration * 2)));
        const beats = [];
        let lastBeat = -1;
        for (let i = 2; i < n - 2; i++) {
            const val = Number(peaks[i]);
            if (val < maxP * 0.35) continue;
            if (val < Number(peaks[i-1]) || val < Number(peaks[i+1]) || val < Number(peaks[i-2]) || val < Number(peaks[i+2])) continue;
            let sum = 0, cnt = 0;
            for (let j = Math.max(0, i - win); j <= Math.min(n - 1, i + win); j++) { sum += Number(peaks[j]); cnt++; }
            if (val > (sum / Math.max(1, cnt)) * 1.3) {
                const sec = Number(((i / (n - 1)) * duration).toFixed(3));
                if (sec - lastBeat >= 0.32) {
                    beats.push(sec);
                    lastBeat = sec;
                }
            }
        }
        return beats;
    }
    /**
     * Lay clips out so that they change on a beat: every `every` beats, or with 0 on the beat nearest to where clips of equal length
     * would change. Clips that repeat (`loop`) are written out until the video ends, up to `most`, as the first beat is seldom at 0 and
     * a second round would miss the beat by that much. Returns the clips as [number, seconds], or null when the clips do not fit.
     */
    function beatCuts({beats, total, count, every=0, loop=false, most=100}) {
        const SHORTEST=.35, round=value=>Math.round(value*100)/100, cuts=[];
        if(every) {
            const beat=beats.length>1?(beats[beats.length-1]-beats[0])/(beats.length-1):0;
            // A long beginning without a beat is a stretch of its own.
            for(let i=beats[0]>=every*beat/2?0:every;i<beats.length;i+=every) {
                if(beats[i]>=SHORTEST&&beats[i]<=total-SHORTEST&&beats[i]-(cuts[cuts.length-1]||0)>=Math.min(SHORTEST,every*beat*.6)) cuts.push(round(beats[i]));
            }
            const clips=loop?Math.min(most,Math.max(count,cuts.length+1)):count;
            if(cuts.length<clips-1) return null;
            const result=Array.from({length:clips},(_,i)=>[i%count,round((cuts[i]??total)-(cuts[i-1]||0))]);
            if(loop&&cuts.length>=clips) {
                // All of it starts over: take off what the first clip has more than its beats, so that the next round is on the beat again.
                const span=every*beat, left=result[clips-1][1]-((cuts[0]%span)+span)%span;
                result[clips-1][1]=round(left<SHORTEST?left+span:left);
            }
            return result;
        }
        let last=0;
        const shortest=Math.min(SHORTEST,total/count);
        return Array.from({length:count},(_,i)=>{
            if(i===count-1) return [i,Math.max(.1,round(total-last))];
            const ideal=(i+1)*total/count, least=last+shortest, latest=total-shortest*(count-1-i);
            const near=beats.filter(b=>b>=least&&b<=latest), before=last;
            // Without a beat in reach the clip before it may have taken the place where this one would change.
            last=round(near.length?near.reduce((best,b)=>Math.abs(b-ideal)<Math.abs(best-ideal)?b:best):Math.max(least,Math.min(latest,ideal)));
            return [i,round(last-before)];
        });
    }
    /** How clips look apart from their length, to tell copies from clips that were changed. */
    const looksOf=clips=>clips.map(({duration,...clip})=>JSON.stringify(clip));
    /**
     * The clips cut on the beat (`beatCuts`), or null when they do not fit. Clips that repeat were written out by the choice before this one, so
     * the next choice starts from the clips that they repeat. Equal lengths need to know how many that were (`from`). When one of the copies was changed since then,
     * only copies at the end are left out, never a clip that is there once.
     */
    function onTheBeat(clips,{from=0,...wanted}) {
        const looks=looksOf(clips),laid=count=>beatCuts({...wanted,count})?.map(([index,duration])=>({...clips[index],duration}))||null;
        if(!wanted.loop) return laid(clips.length);
        if(!wanted.every) return laid(from||clips.length);
        let count=Math.min(2,clips.length);
        while(count<clips.length&&!looks.every((look,i)=>look===looks[i%count])) count++;
        const fits=laid(count);
        if(fits) return fits;
        const most=laid(1)?.length||0;
        return most>1&&looks.slice(most).every(look=>looks.indexOf(look)<most)?laid(most):null;
    }
    /** What the framings of both halves of a clip are: a clip that glides goes on gliding. */
    const framesOf=(clip,share)=>clip.frame?CaptionFraming.split(clip.frame,share).map(frame=>({frame})):[{},{}];
    function splitSequence(sequence, total, time, loop=true) {
        const fixed=sequence.reduce((sum,c)=>sum+Math.max(0,Number(c.duration)||0),0);
        const autos=sequence.filter(c=>!(Number(c.duration)>0)).length;
        const auto=autos?Math.max(.2,total>fixed?(total-fixed)/autos:total/sequence.length):5;
        const clips=[];let t=0;
        while(t<total-.05) {
            for(const c of sequence) {
                if(t>=total-.05)break;
                const duration=Math.min(Number(c.duration)>0?Number(c.duration):auto,total-t);
                if(duration<.05)throw Error('Clip duration is too short.');
                clips.push({...c,duration});t+=duration;
                if(clips.length>100)throw Error('These clips repeat so often that a split would make more than 100 of them. Make them longer first.');
            }
            if(!loop||autos||!sequence.length)break;
        }
        if(clips.length && t<total-.05)clips[clips.length-1].duration+=total-t;
        t=0;
        for(let i=0;i<clips.length;i++) {
            const c=clips[i],end=t+c.duration;
            if(time>=t&&time<end) {
                const left=Number((time-t).toFixed(3)),right=Number((end-time).toFixed(3));
                if(left<.1||right<.1)throw Error('Split point must be at least 0.1 seconds from a clip boundary.');
                if(clips.length>=100)throw Error('A video can have up to 100 clips.');
                const [before,after]=framesOf(c,left/c.duration);
                clips.splice(i,1,{...c,...before,duration:left},{...c,...after,duration:right,source_start:(Number(c.source_start)||0)+left*(Number(c.speed)||1)});
                return clips;
            }
            t=end;
        }
        throw Error('Place the playhead inside a clip.');
    }
    /** The clips with a picture that stands still, `into` seconds after clip `index` begins, and where it is. `long` is how long that clip plays. */
    function freezeSequence(clips,index,into,long,still) {
        const item=clips[index],left=long-into,speed=Number(item.speed)||1,round=value=>Math.round(value*1000)/1000,[before,after]=framesOf(item,into/long);
        const held={...still,...(item.frame?{frame:CaptionFraming.at(item.frame,into/long)}:{})};
        // Close to an end of the clip the picture goes before or after it, without cutting off a sliver.
        const parts=into<.1?[held,{...item,duration:long}]:left<.1?[{...item,duration:long},held]
            :[{...item,...before,duration:round(into)},held,{...item,...after,duration:round(left),source_start:round((Number(item.source_start)||0)+into*speed)}];
        return {clips:[...clips.slice(0,index),...parts,...clips.slice(index+1)],at:index+parts.indexOf(held)};
    }
    function splitCaption(cue,time,newId){
        const left=JSON.parse(JSON.stringify(cue)),right=JSON.parse(JSON.stringify(cue));
        const tokens=cue.text.trim().split(/\s+/);
        if(tokens.length<2||time<=cue.start||time>=cue.end)throw Error('Choose a split inside a caption with at least two words.');
        let index=Math.max(1,Math.min(tokens.length-1,Math.round(tokens.length*(time-cue.start)/(cue.end-cue.start))));
        let cut=time;
        if(cue.words?.length===tokens.length){
            index=1;
            for(let i=1;i<cue.words.length;i++)if(Math.abs(cue.words[i].start-time)<Math.abs(cue.words[index].start-time))index=i;
            cut=cue.words[index].start;
            if(cue.words[index-1].end>cut)throw Error('Fix overlapping word timings before splitting.');
            left.words=cue.words.slice(0,index);right.words=cue.words.slice(index);
        }else{left.words=[];right.words=[];}
        left.end=cut;right.start=cut;right.id=newId;
        left.text=tokens.slice(0,index).join(' ');right.text=tokens.slice(index).join(' ');
        for(const part of [left,right])for(const tr of Object.values(part.translations||{})){tr.status='stale';tr.locked=false;tr.note='Original line split. Review and adapt this translation.';}
        return [left,right];
    }
    function mergeCaptions(left,right){
        const merged=JSON.parse(JSON.stringify(left));merged.end=right.end;merged.text=left.text+' '+right.text;
        merged.words=left.words?.length&&right.words?.length?[...left.words,...right.words]:[];
        // Combined text is kept but marked stale (empty source): it always needs review, never auto-approves.
        const languages=new Set([...Object.keys(left.translations||{}),...Object.keys(right.translations||{})]);
        merged.translations=Object.fromEntries([...languages].map(lang=>[lang,{
            text:[left.translations?.[lang]?.text,right.translations?.[lang]?.text].filter(Boolean).join(' '),
            source:'',status:'stale',locked:false,note:'Original lines merged. Review this combined translation.'}]));
        return merged;
    }
    /* Translation record contract (docs/v5-architecture.md): source = sha256(normalizeWs(cue.text)).
       The whitespace class is identical to assets/lyric_tracks.py so both sides hash the same bytes. */
    const WHITESPACE=/[ \t\n\r\f\v\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/g;
    const TRANSLATION_STATUSES=['approved','review','stale'];
    function normalizeWs(text){return String(text??'').replace(WHITESPACE,' ').replace(/^ +| +$/g,'');}
    /** Same line apart from capitals, spaces and punctuation. Same rule as same_words in assets/lyric_tracks.py. */
    function sameWords(first,second){
        if(normalizeWs(first)===normalizeWs(second))return true;
        const words=text=>String(text??'').toLowerCase().replace(/[^\p{L}\p{M}\p{N}]/gu,'');
        return Boolean(words(first))&&words(first)===words(second);
    }
    async function sourceHash(text){
        const digest=await globalThis.crypto.subtle.digest('SHA-256',new TextEncoder().encode(normalizeWs(text)));
        return Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,'0')).join('');
    }
    /** The only writer of cue.translations records. */
    async function setCueTranslation(cue,lang,text,{status='approved',locked,note}={}){
        if(!/^[a-z]{2,3}$/.test(String(lang)))throw Error('Choose a supported translation language.');
        if(!TRANSLATION_STATUSES.includes(status))throw Error('Invalid translation review state.');
        const value=String(text??'');
        if(value.length>2000)throw Error('A translation must contain at most 2,000 characters.');
        let lineText,source;
        do{lineText=cue.text;source=await sourceHash(lineText);}while(cue.text!==lineText);
        const previous=cue.translations?.[lang]||{};
        const record={text:value.trim(),source,status,locked:Boolean(locked??previous.locked??false),
            note:String(note??previous.note??'').slice(0,500)};
        cue.translations={...(cue.translations||{}),[lang]:record};
        return record;
    }
    function translationState(cue,lang,style={}){
        const entry=cue?.translations?.[lang];
        const hasText=Boolean(entry?.text?.trim());
        const duplicate=hasText&&sameWords(entry.text,cue.text);
        return {entry,hasText,duplicate:duplicate&&entry.status==='approved',pending:hasText&&entry.status!=='approved',
            hiddenDuplicate:duplicate&&entry.status==='approved'&&style.track_mode==='both'&&style.hide_duplicate_translation!==false&&!cue.show_duplicate_translation};
    }
    /** What a line needs from a person: 'missing', 'old' or 'unsure' for its translation, 'timing', or '' for nothing.
        A missing translation only counts when the captions on the video use one and the song has some already. */
    function lineNeed(cue,lang,wanted){
        const entry=cue?.translations?.[lang],text=entry?.text?.trim();
        if(wanted&&!text)return 'missing';
        if(wanted&&entry.status==='stale')return 'old';
        if(wanted&&entry.status!=='approved')return 'unsure';
        return cue?.karaoke?.state==='review'?'timing':'';
    }
    function wantsTranslation(cues,lang,style={}){
        return Boolean(style.track_mode&&style.track_mode!=='original'&&(cues||[]).some(c=>c.translations?.[lang]?.text?.trim()));
    }
    function chunkCues(cues,maxWords=3,makeId){
        const limit=Math.max(1,Math.round(Number(maxWords)||3));
        const out=[];
        for(const cue of cues||[]){
            const tokens=String(cue.text||'').trim().split(/\s+/).filter(Boolean);
            if(tokens.length<=limit){out.push(JSON.parse(JSON.stringify(cue)));continue;}
            const hasWords=Array.isArray(cue.words)&&cue.words.length===tokens.length;
            const cueStart=Number(cue.start),cueEnd=Number(cue.end),totalDur=cueEnd-cueStart;
            const totalParts=Math.ceil(tokens.length/limit);
            if(!hasWords&&(totalDur/totalParts)<0.05){out.push(JSON.parse(JSON.stringify(cue)));continue;}
            const parts=[];
            let validSplit=true;
            for(let p=0,offset=0;offset<tokens.length;p++,offset+=limit){
                const part=JSON.parse(JSON.stringify(cue));
                const sliceTokens=tokens.slice(offset,offset+limit);
                part.id=p===0?cue.id:(makeId?makeId(cue,p):`${cue.id}_${p}`.slice(0,80));
                part.text=sliceTokens.join(' ');
                if(hasWords){
                    const wSlice=JSON.parse(JSON.stringify(cue.words.slice(offset,offset+sliceTokens.length)));
                    const nextWordStart=offset+sliceTokens.length<cue.words.length?Number(cue.words[offset+sliceTokens.length].start):cueEnd;
                    const s=Number(Number(wSlice[0].start).toFixed(3));
                    const rawEnd=Number(wSlice[wSlice.length-1].end);
                    const e=Number(Math.min(nextWordStart,Math.max(s+0.01,rawEnd)).toFixed(3));
                    if(!(e>s)||e>nextWordStart+0.0005){validSplit=false;break;}
                    wSlice.forEach(w=>{
                        w.start=Number(Math.max(s,Math.min(e,Number(w.start))).toFixed(3));
                        w.end=Number(Math.max(s,Math.min(e,Number(w.end))).toFixed(3));
                    });
                    if(wSlice.some((w,idx)=>!(w.end>w.start)||(idx>0&&w.start<wSlice[idx-1].end))){validSplit=false;break;}
                    part.start=s;part.end=e;part.words=wSlice;
                }else{
                    part.words=[];
                    const s=p===0?Number(cueStart.toFixed(3)):parts[parts.length-1].end;
                    const e=offset+sliceTokens.length>=tokens.length?Number(cueEnd.toFixed(3)):Number((cueStart+totalDur*((offset+sliceTokens.length)/tokens.length)).toFixed(3));
                    if(!(e>s)){validSplit=false;break;}
                    part.start=s;part.end=e;
                }
                if(totalParts>1){
                    for(const tr of Object.values(part.translations||{})){
                        tr.status='stale';tr.locked=false;tr.note='Original line chunked. Review and adapt this translation.';
                    }
                }
                parts.push(part);
            }
            if(!validSplit||!parts.length){out.push(JSON.parse(JSON.stringify(cue)));}
            else out.push(...parts);
        }
        return out;
    }
    function transformCuesText(cues,mode){
        const apply=s=>{
            const raw=String(s||'');
            if(mode==='upper')return raw.toLocaleUpperCase();
            if(mode==='lower')return raw.toLocaleLowerCase();
            if(mode==='title')return raw.replace(/\S+/g,w=>w.charAt(0).toLocaleUpperCase()+w.slice(1).toLocaleLowerCase());
            if(mode==='strip_punct')return raw.replace(/([A-Za-z\u00C0-\u024F])[.,;]+(?=\s|$)/g,'$1').replace(/[.,;]+$/g,'').replace(/\s+/g,' ').trim();
            return raw;
        };
        return (cues||[]).map(cue=>{
            const next=JSON.parse(JSON.stringify(cue));
            const transformed=apply(next.text).trim();
            if(!transformed){
                next.text=cue.text;
                next.words=JSON.parse(JSON.stringify(cue.words||[]));
                return next;
            }
            next.text=transformed;
            if(Array.isArray(next.words)){
                next.words=next.words.map(w=>({...w,text:apply(w.text).trim()})).filter(w=>w.text);
                const textTokens=next.text.trim().split(/\s+/).filter(Boolean).join(' ');
                const wordTokens=next.words.map(w=>w.text).join(' ').trim().split(/\s+/).filter(Boolean).join(' ');
                if(next.words.length&&wordTokens!==textTokens)next.words=[];
            }
            return next;
        });
    }
    function closeGapsAndFixOverlaps(cues,duration=Infinity,maxGap=0.35){
        const out=JSON.parse(JSON.stringify(cues||[])).sort((a,b)=>Number(a.start)-Number(b.start));
        const limit=Number.isFinite(Number(duration))&&Number(duration)>0?Number(duration):Infinity;
        const gapMax=Math.max(0,Number(maxGap)||0);
        for(let i=0;i<out.length;i++){
            const cur=out[i];
            cur.start=Number(Math.max(0,Math.min(limit-0.05,Number(cur.start)||0)).toFixed(3));
            cur.end=Number(Math.min(limit,Math.max(cur.start+0.05,Number(cur.end)||cur.start+0.05)).toFixed(3));
            if(i+1<out.length){
                const nxt=out[i+1];
                const nxtStart=Math.max(0,Number(nxt.start)||0);
                if(cur.end>nxtStart){
                    const clampedEnd=Math.max(cur.start+0.05,Math.min(cur.end,nxtStart));
                    cur.end=Number(Math.min(limit,clampedEnd).toFixed(3));
                    if(cur.end>nxtStart){
                        nxt.start=cur.end;
                        nxt.end=Number(Math.min(limit,Math.max(nxt.start+0.05,Number(nxt.end)||nxt.start+0.05)).toFixed(3));
                    }
                }else if(nxtStart-cur.end>0&&nxtStart-cur.end<=gapMax){
                    cur.end=Number(Math.min(limit,nxtStart).toFixed(3));
                }
            }
            if(Array.isArray(cur.words)){
                for(const w of cur.words){
                    w.start=Number(Math.max(cur.start,Math.min(cur.end,Number(w.start)||cur.start)).toFixed(3));
                    w.end=Number(Math.max(w.start,Math.min(cur.end,Number(w.end)||w.start)).toFixed(3));
                }
            }
        }
        return out;
    }
    /* Embedded copy of static/anim_constants.json (fallback if the fetch fails); the export reads the same file. */
    const ANIM_DEFAULTS={
        fade:{duration:0.18},
        pop:{duration:0.16,from_scale:0.85},
        zoom_in:{duration:0.2,from_scale:0.7},
        bounce:{duration:0.28,from_scale:0.65,peak_scale:1.12,peak_at:0.6},
        blur_in:{duration:0.22,max_blur:0.012},
        slide_up:{duration:0.18,offset:0.035},
        typewriter:{char_duration:0.045,min_duration:0.4,word_reveal:0.85,min_word:0.08},
        word_pop:{scale:1.15},
        word_box:{pad_x:0.18,pad_y:0.08,radius:0.2},
        glow:{radius:0.0066},
        title:{fade_in:0.25,fade_out:0.35,y:0.28,scale:1.25,pad_x:0.45,pad_y:0.14,radius:0.28}
    };
    function mergeAnimConstants(loaded){
        const result=JSON.parse(JSON.stringify(ANIM_DEFAULTS));
        for(const [group,values] of Object.entries(result)){
            for(const key of Object.keys(values)){
                const value=Number(loaded?.[group]?.[key]);
                if(Number.isFinite(value)&&value>=0)values[key]=value;
            }
        }
        return result;
    }
    function entranceScale(anim,elapsed,constants=ANIM_DEFAULTS){
        const spec=constants[anim];
        const progress=Math.min(1,Math.max(0,elapsed)/spec.duration);
        if(spec.peak_scale!=null){
            const peakAt=spec.peak_at;
            if(progress<=peakAt)return spec.from_scale+(spec.peak_scale-spec.from_scale)*(progress/peakAt);
            return spec.peak_scale+(1-spec.peak_scale)*((progress-peakAt)/(1-peakAt));
        }
        return spec.from_scale+(1-spec.from_scale)*progress;
    }
    function computeLiveMusicState(vt, mp3Dur, cfg = {}, cues = []) {
        const mainVol = Math.max(0, Number(cfg.mainVol ?? 1) || 0);
        const musicVol = Math.max(0, Number(cfg.musicVol ?? 0.35) || 0);
        const start = Math.max(0, Number(cfg.start) || 0);
        const offset = Math.max(0, Number(cfg.offset) || 0);
        const maxDur = Math.max(0, Number(cfg.duration) || 0);
        const fadeIn = Math.max(0, Number(cfg.fadeIn) || 0);
        const fadeOut = Math.max(0, Number(cfg.fadeOut) || 0);
        const loop = Boolean(cfg.loop);
        const ducking = Boolean(cfg.ducking);
        const separate = Boolean(cfg.separate), norm = separate ? 1 : Math.max(1, mainVol, musicVol);
        const videoVolume = Math.max(0, Math.min(1, mainVol / norm));
        const timeSec = Number(vt);
        const rel = timeSec - offset;
        if (!Number.isFinite(rel) || rel < 0 || (maxDur > 0 && rel > maxDur)) {
            return { active: false, targetTime: start, videoVolume, musicVolume: 0, ducked: false };
        }
        const durNum = Number(mp3Dur);
        const avail = (Number.isFinite(durNum) && durNum > start + 0.05) ? (durNum - start) : 0;
        if (!loop && avail > 0 && rel >= avail) {
            return { active: false, targetTime: durNum, videoVolume, musicVolume: 0, ducked: false };
        }
        const targetTime = start + (loop && avail > 0 ? (rel % avail) : rel);
        const playWin = maxDur > 0 ? (!loop && avail > 0 ? Math.min(maxDur, avail) : maxDur) : (!loop && avail > 0 ? avail : 0);
        let env = 1;
        if (fadeIn > 0 && rel < fadeIn) env *= Math.max(0, Math.min(1, rel / fadeIn));
        if (fadeOut > 0 && playWin > 0 && (playWin - rel) < fadeOut) env *= Math.max(0, Math.min(1, (playWin - rel) / fadeOut));
        const ducked = ducking && !separate && Array.isArray(cues) && cues.some((c) => timeSec >= Number(c.start) - 0.08 && timeSec <= Number(c.end) + 0.12);
        if (ducked) env *= 0.35;
        const musicVolume = Math.max(0, Math.min(separate ? 2 : 1, (musicVol * env) / norm));
        return { active: true, targetTime, videoVolume, musicVolume, ducked };
    }
    /**
     * Trim a main clip by one of its ends, by `delta` seconds of the timeline (to the right is more).
     *
     * `plan` is the clips as they play, `at` the block that is dragged, and `total` where the video ends. `owns` says for each clip
     * whether its own sound is the main sound, `kinds` whether it is a picture, `lengths` how long its file is, if known.
     * Clips of your own video that take their sound with them (`linked`) make the video: one that gets shorter makes the video
     * shorter, and everything behind it moves up, whatever kind of clip it is. Under a song a clip leaves the sound alone: the song
     * keeps its length, the clips behind move up, and the time that nothing fills stays open.
     * Returns the clips, the settings that go with them, and the seconds that were really moved.
     */
    function trimClip({clips, plan, at, side, delta, start, end, total, soundLength, loop, rest, kinds, owns, lengths=[]}) {
        const within=(value,low,high)=>Math.max(low,Math.min(high,value));
        const block=plan[at],index=block.index,round=value=>Math.round(value*1000)/1000,SHORTEST=.2;
        const next=clips.map(clip=>({...clip})),clip=next[index],image=kinds[index]==='image',repeats=plan.length>clips.length;
        const speed=Number(clip.speed)||1,skipped=Number(clip.source_start)||0;
        if(clips.some(one=>one.linked)) {
            const there=image?600:lengths[index]?(lengths[index]-skipped)/speed:block.duration+(soundLength||0);  // as much as the file has
            const moved=side==='start'?within(delta,image?block.duration-there:-skipped/speed,block.duration-SHORTEST):within(delta,SHORTEST-block.duration,Math.max(0,there-block.duration));
            if(side==='start'&&!image)clip.source_start=round(skipped+moved*speed);
            clip.duration=round(block.duration+(side==='start'?-moved:moved));
            return {clips:next,start,end,moved,loop:false,rest};
        }
        // Clips that share the time evenly would all change with this one, so they keep the time they have now.
        if(next.length>1)for(const one of plan)if(!(Number(next[one.index].duration)>0))next[one.index].duration=round(one.duration);
        const open=repeats?{loop,rest}:{loop:false,rest:'color'};
        if(side==='start'&&!image) {
            const leads=owns[index]&&at===0,moved=Math.max(-skipped/speed,Math.min(block.duration-SHORTEST,delta));
            clip.source_start=round(skipped+moved*speed);
            const fixed=Number(clip.duration)>0;
            if(fixed)clip.duration=round(block.duration-moved);
            return {clips:next,start:leads?round(Math.max(0,start+moved)):start,end,moved,...(leads||!fixed?{loop,rest}:open)};
        }
        const sign=side==='start'?-1:1;  // a picture only gets shorter or longer
        const ends=owns[index]&&at===plan.length-1&&block.start+block.duration>total-.05;
        const there=lengths[index]&&!image&&!loop?(lengths[index]-skipped)/speed:Infinity;  // as much as the file has left
        const longest=Math.max(block.duration,ends?block.duration+soundLength-end:Math.min(total-block.start,there));
        const duration=Math.max(SHORTEST,Math.min(longest,block.duration+sign*delta)),change=duration-block.duration;
        if(ends) {
            if(!repeats&&Number(clip.duration)>0)clip.duration=round(duration);
            return {clips:next,start,end:round(end+change),moved:change,loop,rest};
        }
        clip.duration=round(duration);
        return {clips:next,start,end,moved:sign*change,...open};
    }
    /** `text` with line breaks in the place of some spaces, where the exported video has them. As balanced in assets/lyric_layout.py. */
    function balanced(text, widest, reach, air) {
        const words = [], soft = new Set(), starts = [0];
        let end = 0;
        for (const match of text.matchAll(/[^ \n]+/g)) {
            const between = text.slice(end, match.index), at = match.index, [before, after] = air(match[0], at), far = reach(at + match[0].length);
            words.push({left: reach(at) + before, right: far - after, end: far, hard: between.includes('\n'), at});
            end = at + match[0].length;
        }
        for (let at = 1; at < words.length; at++) {
            if (words[at].hard) starts.push(at);
            else if (words[at].right - words[starts.at(-1)].left >= widest) { starts.push(at); soft.add(at); }
        }
        for (let changed = true; changed;) {
            changed = false;
            for (let number = 1; number < starts.length; number++) {
                const line = starts[number - 1], after = starts[number], stop = starts[number + 1] ?? words.length;
                if (!soft.has(after) || after - 1 <= line) continue;
                const last = words[stop - 1][stop === words.length ? 'right' : 'end'];
                const now = Math.abs((words[after - 1].end - words[line].left) - (last - words[after].left));
                const then = Math.abs((words[after - 2].right - words[line].left) - (last - words[after - 1].left));
                if (then < now) { soft.delete(after); soft.add(after - 1); starts[number] = after - 1; changed = true; }
            }
        }
        const letters = text.split('');
        for (const at of soft) letters[words[at].at - 1] = '\n';
        return letters.join('');
    }
    /** The font that draws each letter in the export. A space has the font of the letters before it, or the caption's own when each word is written alone. */
    function fontsOf(text, font, letters, byWord) {
        let last = font;
        return text.split('').map(letter => {
            if (letter.trim()) last = letters[letter] ?? font;
            else if (byWord) last = font;
            return last;
        });
    }
    /** How far each line of a caption reaches above and below its letters' line in the export, in ems. The last one ends where the caption stands. */
    function lineReach(text, font, {letters, heights, middle}, byWord) {
        const lines = [new Set()], used = new Set();
        fontsOf(text, font, letters, byWord).forEach((name, at) => {
            lines.at(-1).add(name);
            if (text[at].trim()) used.add(name);
            if (text[at] === '\n') lines.push(new Set());
        });
        const most = (names, side) => Math.max(...[...names].map(name => (heights[name] ?? heights[font])[side]));
        const reach = lines.map(names => { const of = names.size ? names : [font]; return {above: most(of, 0), below: most(of, 1)}; });
        reach.at(-1).below -= most(used.size ? used : [font], 1) - 1.15 / 2 - middle;  // letters_drop in captions.py
        return reach;
    }
    return {balanced, fontsOf, lineReach, validate, visualizerBars, detectBeats, beatCuts, looksOf, onTheBeat, freezeSequence, splitSequence, trimClip, splitCaption, mergeCaptions,
        chunkCues, transformCuesText, closeGapsAndFixOverlaps, computeLiveMusicState,
        normalizeWs, sameWords, sourceHash, setCueTranslation, translationState, lineNeed, wantsTranslation, ANIM_DEFAULTS, mergeAnimConstants, entranceScale};
})();
if(typeof module!=="undefined" && module.exports) module.exports=CaptionTiming;
/* Local caption editor. All imported text is rendered through textContent. */
(() => {
    'use strict';
    if(typeof document==='undefined')return;
    const $ = id => document.getElementById(id);
    /** The main video, whether it is one finished file or its clips played one after another. */
    const video = CaptionPlayer.mount($('video'), {holder:$('stageClips'), person:$('stagePerson'), behind:()=>CaptionPerson.used(project,styleOf,rowStyle), url:name=>media(name), settings:()=>({...compositionSettings(),own_size:project?.studio?.settings?.own_size,...(crop?.picking()?{whole:true,fit:'fit',follow:'',zoom:0,keyframe_end_x:50,keyframe_end_y:50,x:50,y:50}:{})}),crop:settings=>crop?.now(settings)});
    /** Following a face with the main video: captions_crop.js. */
    let crop=null;
    const token = document.querySelector('meta[name="media-token"]').content;
    const copy = value => JSON.parse(JSON.stringify(value));
    /** Greek for the fonts that have none: the same pairs as GREEK_PARTNERS in assets/lyric_fonts.py. */
    const greekPartners={Montserrat:'Geom Light Greek',Oswald:'Sofia Sans Extra Condensed SemiBold Greek',Lobster:'Playpen Sans SemiBold Greek',Bangers:'Comic Relief Bold Greek'};
    /** The chosen font, then the fonts the exported video falls back to for Greek and Korean. */
    const fontStack=style=>[style.font,style.greek_match&&greekPartners[style.font],style.font==='Impact'&&'Black Han Sans','Roboto','Noto Sans KR']
        .filter(Boolean).map(font=>`"${font}"`).join(',')+',sans-serif';
    /** The font a whole line is drawn in: a Chinese or Japanese line gets one that holds all its characters. As line_font in captions.py. */
    const ownFonts=new Set(),HAN=/[\u3400-\u9fff]/,KANA=/[\u3040-\u30ff]/,KOREAN=/[\uac00-\ud7af]/;
    const fontOption=font=>[...$('font').options].find(option=>option.value===font);
    function lineFont(text,font) {
        const madeFor=fontOption(font)?.dataset?.madeFor;
        if(KOREAN.test(text)||!(HAN.test(text)||KANA.test(text))) return font;
        if(KANA.test(text)||project.cues.some(c=>KANA.test(c.text))) return madeFor==='zh'&&font!=='Noto Sans SC'?'Noto Sans KR':font;
        return ownFonts.has(font)&&madeFor!=='ja'?font:'Microsoft YaHei';
    }
    /** Whether a line must be broken by the shared layout: Chinese and Japanese, and a word wider than the picture. As needs_rows in captions.py. */
    const ruler=document.createElement('canvas').getContext?.('2d');
    function needsRows(text,style,height) {
        if(HAN.test(text)||KANA.test(text)) return true;
        const longWords=text.split(/\s+/).filter(word=>word.length>=12);
        if(!longWords.length||!ruler) return false;
        ruler.font=`${height*style.size/100}px ${fontStack(style)}`;
        return longWords.some(word=>ruler.measureText(word)?.width>$('stage').clientWidth);
    }
    /** A caption's text with its line breaks. They are looked for once for each text and look, with large letters, as the export does. */
    const brokenLines=new Map();
    document.fonts?.addEventListener?.('loadingdone',()=>{brokenLines.clear();drawCaption();});
    function inLines(text,style,byWord) {
        if(!ruler||!text.includes(' ')) return text;
        const exported=breaksOf(text,style,byWord);
        if(exported!==undefined) return exported;  // until the answer is there, the same sums are done here, with a window's own measures
        const known=linesOf(text,style),font=`1000px ${fontStack(style)}`,widest=(project.width-2*Math.round(project.width*.06))*100000/project.height/style.size,key=[font,widest,byWord,known?.answers||0,text].join('|');
        if(!brokenLines.has(key)) {
            if(brokenLines.size>2000) brokenLines.clear();
            // Each stretch of letters is measured in the very font that draws it in the export.
            const names=known&&CaptionTiming.fontsOf(text,style.font,known.letters,byWord);
            const measure=(part,at)=>{ruler.font=names?`1000px "${names[at]}",${fontStack(style)}`:font;return ruler.measureText(part);};
            const reach=end=>{
                let wide=0;
                for(let at=0,to;at<end;at=to) {
                    for(to=at+1;to<end&&names?.[to]===names?.[at];) to++;
                    wide+=measure(text.slice(at,to),at)?.width||0;
                }
                return wide;
            };
            const air=(word,at)=>{
                const first=measure(word[0],at),last=measure(word.at(-1),at+word.length-1);
                return first&&last?[-first.actualBoundingBoxLeft,last.width-last.actualBoundingBoxRight]:[0,0];
            };
            brokenLines.set(key,CaptionTiming.balanced(text,widest,reach,air));
        }
        return brokenLines.get(key);
    }
    /** Where the export breaks each caption with this look. Asked once for all captions, when the look has stopped changing. */
    let breaks={key:'',texts:new Map()},breaksTimer=0;
    function breaksOf(text,style,byWord) {
        const key=[project.id,project.width,project.height,style.font,!!style.greek_match,style.size,byWord,ownFonts.has(style.font)].join('|');
        if(breaks.key!==key) breaks={key,texts:new Map()};
        if(!breaks.texts.has(text)) {
            const asking=breaks,ask=()=>{
                if(breaks!==asking) return;
                const texts=[...new Set([text,...project.cues.map(c=>c.text)])].filter(one=>one.includes(' ')&&asking.texts.get(one)===undefined).slice(0,5000);
                api('/api/captions/fonts/breaks','POST',{texts,font:style.font,size:style.size,greek_match:!!style.greek_match,by_word:!!byWord,width:project.width,height:project.height,
                    kana:project.cues.some(c=>KANA.test(c.text))}).then(found=>{texts.forEach((one,at)=>asking.texts.set(one,found.texts[at]));if(breaks===asking) drawCaption();}).catch(()=>{});
            };
            breaks.texts.set(text,undefined);
            clearTimeout(breaksTimer);breaksTimer=setTimeout(ask,150);
        }
        return breaks.texts.get(text);
    }
    /** How the export spaces lines: which font draws each letter and how high each font is. Asked once for all letters of the captions. */
    const fontLines=new Map();
    function linesOf(text,style) {
        const key=[style.font,!!style.greek_match,ownFonts.has(style.font)].join('|');
        if(!fontLines.has(key)) fontLines.set(key,{asked:new Set(),letters:{},heights:{},middle:0,answers:0});
        const known=fontLines.get(key),fresh=letters=>[...new Set(letters)].filter(letter=>letter.trim()&&!known.asked.has(letter));
        if(fresh(text).length) {
            const wanted=fresh(text+project.cues.map(c=>c.text).join('')).slice(0,2000);
            wanted.forEach(letter=>known.asked.add(letter));
            api('/api/captions/fonts/lines','POST',{text:wanted.join(''),font:style.font,greek_match:!!style.greek_match}).then(found=>{
                Object.assign(known.letters,found.letters);Object.assign(known.heights,found.heights);known.middle=found.middle;known.answers++;drawCaption();
            }).catch(()=>{});  // the lines keep the usual distance
        }
        return known.heights[style.font]?known:null;
    }
    /** Give the lines of a caption the distance they have in the exported video. `content` holds them with their line breaks. */
    function spaceLines(box,content,style,size,byWord) {
        box.style.lineHeight='';
        const text=content.textContent||'';
        if(!text.includes('\n')) return;
        const fonts=linesOf(text,style);
        if(!fonts) return;
        const lines=CaptionTiming.lineReach(text,style.font,fonts,byWord);
        const strut=({above,below})=>{const node=document.createElement('span');Object.assign(node.style,{display:'inline-block',width:'0',height:(above+below)*size+'px',verticalAlign:-below*size+'px'});return node;};
        let line=0;
        const walker=document.createTreeWalker(content,NodeFilter.SHOW_TEXT),nodes=[];
        while(walker.nextNode()) nodes.push(walker.currentNode);
        for(let node of nodes) for(let at;(at=node.data.indexOf('\n'))>=0;) {
            const rest=node.splitText(at);rest.before(strut(lines[line++]));
            node=rest.splitText(1);
        }
        content.append(strut(lines[line]));
        box.style.lineHeight='0';
    }
    const styleKeys = ['behind','romanize','layout_enabled','line_spacing','letter_spacing','box_width','horizontal','alignment','box_padding','box_radius','track_mode','translation_language','translation_gap','hide_duplicate_translation','font','size','color','highlight','outline','outline_color','shadow','shadow_color','position','background','background_color','background_opacity','karaoke','cumulative','word_pop','word_box','animation','glow','visualizer','visualizer_style','visualizer_position','visualizer_height','visualizer_sensitivity','visualizer_color','video_filter','vignette','film_grain','sharpen','chromatic','noise_cancel','voice_isolation','audio_effect'];
    // What the sing-along line and the translation can have on their own, as ROW_KINDS in assets/lyric_layout.py. A translation's size and
    // colour have settings of their own, from before there were rows.
    const ROW_LOOK=['font','size','color','highlight','outline','outline_color','shadow','shadow_color','glow','background','background_color','background_opacity','box_padding','box_radius','letter_spacing','animation','karaoke','cumulative','word_pop','word_box','position','horizontal','alignment','behind'];
    const TRANSLATION_OWN={size:'translation_size',color:'translation_color'},LIT=['karaoke','cumulative','word_pop','word_box'],ROMANIZED_SIZE=.72;
    /** The look of one caption: the video's, with what this caption has of its own. */
    function styleOf(style,cue) {
        const own=cue?.style_override||{},rows={};
        for(const kind of ['romanized','translation']) {const look={...style.rows?.[kind],...own.rows?.[kind]};if(Object.keys(look).length) rows[kind]=look;}
        return {...style,...own,rows};
    }
    /** The look of one row of a caption. A row that was never styled on its own follows the lyrics. As row_style in assets/lyric_layout.py. */
    function rowStyle(style,kind) {
        const own=style.rows?.[kind]||{};
        if(kind==='translation') return {...style,size:style.translation_size??3.5,color:style.translation_color||'#dddddd',karaoke:false,cumulative:false,word_pop:false,word_box:false,animation:'none',...own};
        return kind==='romanized'?{...style,size:style.size*ROMANIZED_SIZE,...own}:style;
    }
    const ownPlace=(style,kind)=>kind!=='original'&&style.rows?.[kind]?.position!==undefined;
    const styleChecks = ['behind','layout_enabled','hide_duplicate_translation','romanize','background','karaoke','cumulative','word_pop','word_box','visualizer','vignette','noise_cancel','voice_isolation'];
    const styleNumbers = ['line_spacing','letter_spacing','box_width','horizontal','box_padding','box_radius','translation_gap','size','outline','shadow','position','background_opacity','glow','visualizer_height','visualizer_sensitivity','film_grain','sharpen','chromatic'];
    const cssVideoFilters = {
        none:'',
        beauty:'blur(0.8px) contrast(1.08) brightness(1.05) saturate(1.15)',
        vhs:'contrast(1.16) saturate(1.12) drop-shadow(2px 0 0 rgba(255,0,80,0.5)) drop-shadow(-2px 0 0 rgba(0,242,234,0.5))',
        teal_orange:'contrast(1.2) saturate(1.25) hue-rotate(-12deg) sepia(0.15)',
        vaporwave:'contrast(1.25) saturate(1.65) hue-rotate(320deg)',
        bling:'contrast(1.25) brightness(1.08) saturate(1.35) drop-shadow(0 0 4px rgba(255,255,255,0.7))',
        fisheye:'contrast(1.05)',
        noir:'contrast(1.4) saturate(0.5) brightness(0.96)',
        bw:'grayscale(1)',
        sepia:'sepia(1)',
        vintage:'sepia(0.45) contrast(1.1) brightness(0.95)',
        cyberpunk:'contrast(1.25) saturate(1.6) hue-rotate(-12deg)',
        warm:'sepia(0.22) saturate(1.2) brightness(1.03)',
        cool:'saturate(1.1) contrast(1.08) hue-rotate(12deg)',
        dramatic:'contrast(1.35) brightness(0.96) saturate(0.85)',
        dreamy:'blur(1.2px) brightness(1.06) contrast(0.95) saturate(1.2)'
    };
    /** What every filter does to every colour, worked out by the export's engine, once it is here. */
    let filterTables=null;
    const filterFor=name=>filterTables?.names.includes(name)&&name!=='none'?{name,table:filterTables.bytes,offset:filterTables.names.indexOf(name)*CaptionColour.SIZE**3*3}:null;
    if(typeof fetch==='function') {
        fetch('/api/captions/colour-tables').then(async answer=>{
            if(!answer.ok) return;
            filterTables={names:answer.headers.get('X-Filters').split(','),bytes:new Uint8Array(await answer.arrayBuffer())};
            drawCaption();
        }).catch(()=>{});  // the filters are imitated then, as before
    }
    let ANIM = CaptionTiming.mergeAnimConstants(CaptionTiming.ANIM_DEFAULTS);
    if(typeof fetch==='function'){
        fetch('/static/anim_constants.json').then(r=>r.ok?r.json():null)
            .then(data=>{if(data&&typeof data==='object'&&data.fade){ANIM=CaptionTiming.mergeAnimConstants(data);}})
            .catch(()=>{});
    }
    let project = null, selected = -1, history = [], future = [], dirty = false;
    let compFilledSource = null;
    let saveTimer, pollTimer, saving = null, generation = 0, busy = false, dragging = false, pendingPreview = false, pendingExport = false;
    const clockNow = () => (typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now());
    let animPreviewStart = 0, animPreviewType = null;
    function triggerAnimationPreview(type) {
        animPreviewType = type || (project?.style?.animation) || 'none';
        animPreviewStart = clockNow();
        drawCaption();
    }
    /**
     * Tell the person something above the preview. What is done goes away by itself, what goes on ("…") stays while it does, and
     * what failed stays until it is closed.
     */
    let sayTimer = 0, statusTold = '', errorClosed = '';
    const say = (text, error = false) => {
        text=text==='Ready'?'':translateMessage(text);
        clearTimeout(sayTimer);
        $('status').textContent = text; $('status').classList.toggle('error', error);
        document.querySelectorAll('dialog[open] .dialogStatus').forEach(node=>{node.textContent=error?text:'';});
        if (!text) return;
        if (error) {
            const close = document.createElement('button');
            close.type = 'button'; close.className = 'closeStatus'; close.textContent = '×';
            close.title = T('Close'); close.setAttribute('aria-label', close.title);
            close.onclick = () => { errorClosed = statusKey(); say(''); };
            $('status').append(close);
        } else if (!goesOn(text)) hideSoon(text);
    };
    const goesOn = text => busy && /…|%\s*$/.test(text);
    const hideSoon = text => { sayTimer = setTimeout(() => { if (!$('status').classList.contains('error')) say(''); }, Math.min(10000, 3500 + text.length * 50)); };
    const statusKey = () => `${project?.id}|${project?.state}|${project?.status}`;
    /** What the last job of the project left to say. It is said once: the project keeps it, and it would come back with every change. */
    function sayStatus() {
        const key=statusKey(),failed=project.state==='error',before=statusTold;
        statusTold=key;
        if(project.state==='busy') say(project.status);
        else if(failed&&key!==errorClosed) { say(project.status,true); offerSetup(project.setup_hint); if(key!==before) setUpSince(); }
        else if(!failed&&key!==before) say(project.status);
        else if(/…$/.test($('status').textContent)) say('');  // it was about work that is done now
    }
    /** The project remembers that something was missing on this PC, also after it was set up and the app restarted. Then say how to go on instead. */
    async function setUpSince() {
        const hint=project?.setup_hint,key=statusKey();
        if(!hint||project.state!=='error'||key===errorClosed||!await window.aiSetupReady?.(hint)||statusKey()!==key) return;
        errorClosed=key;
        say(T('Everything for this is on your PC now. You can go on where you stopped.'));
        if(!project.cues.length) $('getCaptions').hidden=false;
    }
    window.addEventListener('ai-setup-says',event=>say(event.detail));
    window.addEventListener('ai-setup-changed',()=>{
        const status=$('status');
        if(project?.state==='error') setUpSince();
        else if(status.querySelector('.status-setup')) say('');  // the message of a button that was pressed too early
        if(project&&translationModelsLoaded) refreshTranslationModels();
    });
    /** Append a [Set up AI] action to the status line for a missing local model (never auto-downloads). */
    function offerSetup(hint) {
        if (!hint || typeof window.openAISetup !== 'function') return;
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'status-setup';
        button.textContent = T('Set it up');
        button.onclick = () => window.openAISetup(hint);
        $('status').append(' ', button);
    }
    const media = name => `/api/captions/${project.id}/media/${encodeURIComponent(name)}`;
    const draftKey = kind => `creator-${kind}-${project.id}`;
    function readDraft(kind) {try{return JSON.parse(localStorage.getItem(draftKey(kind)));}catch{return null;}}
    function storeDraft(kind, value) {try{if(value===null)localStorage.removeItem(draftKey(kind));else localStorage.setItem(draftKey(kind),JSON.stringify(value));}catch{}}
    const snapshot = () => copy({cues:project.cues, style:project.style, timing:project.timing, translation_settings:project.translation_settings||{}});
    /** What a save sends: the captions, and the layers with them. Undo keeps the two apart. */
    const unsaved = () => ({...snapshot(), layers:copy(project.layers||[])});
    const current = () => project?.cues[selected];
    const fmt = t => `${Math.floor(t/60)}:${(t%60).toFixed(2).padStart(5,'0')}`;
    async function api(url, method = 'GET', body) {
        const options = {method, headers:{'X-Media-Token':token}};
        if (body instanceof FormData) options.body = body;
        else if (body !== undefined) { options.headers['Content-Type']='application/json'; options.body=JSON.stringify(body); }
        const response = await fetch(url, options);
        const data = await response.json().catch(() => ({error:T('The app could not complete this request. Restart it if the connection was lost.')}));
        if (!response.ok) throw Object.assign(new Error(translateMessage(data.error) || T('Request failed')), {status: response.status, setupHint: data.setup_hint});
        return data;
    }
    const act = fn => async event => { try { await fn(event); } catch (e) { say(e.message, true); offerSetup(e.setupHint); } };
    /** Remember one step that undo can take back. Doing something new ends what redo could bring back. */
    function pushUndo(step, byHand=true) { if(byHand)undoPresses.clear();history.push(step); if (history.length>80) history.shift(); future=[]; }
    /** Undo and Redo pressed while a change is still going in wait for it. */
    const undoPresses=CaptionUndo.presses({blocked:()=>applying?'change':busy?'job':'',step:redo=>takeStep(redo),
        late:()=>say(T('Undo works again when the app is done.'))});
    // A step without a kind is a snapshot of the captions. Every other step names its kind, and the kind
    // knows how to read what is there now and how to put a remembered state back.
    const undoKinds={
        // Any change of the main video: its clips and settings, and the captions and layers that moved with them.
        video:{read:()=>copy({generation,settings:project.studio.settings,assets:project.studio.assets,cues:project.cues,layers:project.layers||[],held:project.held||null}),
               restore:state=>applyChanges({restore:state}).catch(e=>say(e.message,true))},
        layers:{read:()=>copy(project.layers),
                restore:layers=>{project.layers=layers;layersChanged();}},
    };
    function checkpoint(byHand=true) { pushUndo(snapshot(),byHand); }
    function changed(redraw = true) {
        for(const cue of project.cues){if(!cue.id)cue.id='cue_'+Date.now().toString(36)+'_'+Math.random().toString(36).slice(2);}

        if (redraw) {
            const cue=current();project.cues.sort((a,b)=>a.start-b.start);selected=project.cues.indexOf(cue);
        }
        markUnsaved();
        if (redraw) { drawTimeline(); drawList(); fillSelection(); }
        drawCaption();drawKaraokeSummary();behindChanged();
    }
    let behindWas=null;
    /** Words were put behind the person, or in front again. The preview then plays other files, and the app is asked what is left to do. */
    function behindChanged() {
        const now=CaptionPerson.used(project,styleOf,rowStyle);
        if(now!==behindWas&&project?.live) mountVideo();
        behindWas=now;person.look();
    }
    /** Keep what changed in this browser until the app has it, and save it shortly. */
    function markUnsaved() {
        dirty=true; generation++;storeDraft('captions',{revision:project.revision,data:unsaved()}); $('saveStatus').textContent=T('Saving…');
        clearTimeout(saveTimer); saveTimer=setTimeout(() => save().catch(e=>say(e.message,true)),900);
    }
    /** A layer was added, moved, changed or deleted. */
    function layersChanged() {
        markUnsaved();drawTimeline();layerEditor.drawPanel();behindChanged();
    }
    function edit(fn, redraw = true) {
        if (!project || busy) return;
        checkpoint(); fn(); changed(redraw);
    }
    function timingEdit(fn) {
        if(!project||busy)return;
        const before=snapshot(), index=selected;
        try {
            fn();CaptionTiming.validate(project.cues,project.duration);
        } catch(e) {
            Object.assign(project,before);selected=index;
            fillSelection();say(e.message,true);return;
        }
        pushUndo(before);changed();
    }
    async function save() {
        clearTimeout(saveTimer);
        if (sending) { await sending; return save(); }  // the captions wait for the clips they belong on
        if (saving) { await saving; return save(); }
        if (!project || !dirty || busy) return;
        const pid=project.id, version=generation, payload={...unsaved(),revision:project.revision};
        $('saveStatus').textContent=T('Saving…');
        saving=api(`/api/captions/${pid}`,'PUT',payload).then(data=>{
            project.revision=data.revision;
            if(version===generation) { dirty=false;storeDraft('captions',null); $('saveStatus').textContent=T('Saved'); }
        }).catch(e=>{ $('saveStatus').textContent=T('Not saved'); throw e; }).finally(()=>{saving=null;});
        await saving;
        if(dirty) return save();
    }
    function setBusy(value) {
        busy=value;
        document.body?.classList.toggle('is-busy',Boolean(value));
        document.body?.classList.toggle('no-project',!project);
        for(const node of document.querySelectorAll('.style input,.style select,.style button,[data-line-tools] input,[data-line-tools] textarea,[data-line-tools] button,.toolbar button,.toolbar input,#translateBar button,#translateBar select,[data-track],[data-shape-pill],#transcribe,#export,#renderCheck,#srt,#translationSrt,#bilingualSrt,#styledAss,#save,#paste,#subtitleFile,#reload,#undo,#redo,#add,#splitHere,#deleteHere')) node.disabled=value || !project;
        for(const node of document.querySelectorAll('#sequenceList input,#sequenceList select,#sequenceList button'))node.disabled=value||!project;
        for(const id of ['videoFile','projects','openLibrary','newSong','applyComposition','resetCompositionDraft']) $(id).disabled=value;
        for(const id of ['restoreComposition','duplicateProject','recoverEdits']) $(id).disabled=value||!project;
        layerEditor.drawPanel();
    }
    async function listProjects() {
        const items=await api('/api/captions');
        $('projects').replaceChildren(new Option(T('Saved projects…'),''),...items.map(p=>new Option(p.name,p.id)));
        if(project) $('projects').value=project.id;
        drawRecentProjects(items);
        return items;
    }
    /** Start screen card with a still frame from the video. */
    function videoCard(name,detail,src,open) {
        const card=document.createElement('button');card.type='button';card.className='card';
        const frame=document.createElement('video');frame.muted=true;frame.preload='metadata';frame.src=src+'#t=1';frame.tabIndex=-1;
        const title=document.createElement('strong');title.textContent=name;title.title=name;
        const info=document.createElement('small');info.textContent=detail;
        card.append(frame,title,info);card.onclick=act(open);
        return card;
    }
    function drawRecentProjects(items) {
        $('recentSection').hidden=!items.length;
        $('recentProjects').replaceChildren(...items.slice(0,12).map(p=>videoCard(p.name.replace(/\.[a-z0-9]+$/i,''),
            p.lines?Tn(p.lines,'{count} caption','{count} captions'):T('No captions yet'),`/api/captions/${p.id}/media/${p.preview||'preview.mp4'}`,()=>load(p.id))));
    }
    async function showStart() {
        await save();video.pause();
        document.body.classList.add('no-project');
        await listProjects();
    }
    async function load(pid) {
        if(drawing.active()) await drawing.finish(true);
        await save(); video.pause(); clearTimeout(pollTimer);
        clearTimeout(uploadDraftTimer);
        await saveUploadDraft();
        const nextProject=await api(`/api/captions/${pid}`);
        clearUploadInputs();
        video.empty();
        project=nextProject; selected=project.cues.length?0:-1;
        say('');statusTold=project.state==='ready'?statusKey():'';errorClosed='';
        history=[];future=[];undoPresses.clear();dirty=false;generation=0;firstChange=true;
        if(project.width) mountVideo();
        fitZoom();toolbar.home();$('getCaptions').hidden=project.cues.length>0;
        if(!project.cues.length) layout.panel(true);  // making captions starts there
        const ts=project.translation_settings||{};
        $('translationNotes').value=ts.notes||'';$('translationGlossary').value=ts.glossary||'';
        restoringUploads=true;
        try {refresh(); await restoreUploadDraft();} finally {restoringUploads=false;}
        await finishCompositionSubmission();
        await listProjects();
        offerOwnSubtitles().catch(e=>console.warn('No subtitles beside this video:',e.message));
        if(project.state==='busy') poll();
        else if(project.translation_proposal) await applyTranslations();
    }
    function mountVideo() {
        video.show(project,media(project.preview||'preview.mp4'));
        $('empty').hidden=true; $('empty').style.display='none';
        fitVideo();
    }
    function fitVideo() {
        const stage = $('stage');
        if (!stage) return;
        const parent = stage.parentElement;
        const availW = Math.max(160, (parent?.clientWidth || window.innerWidth || 1200) - 24);
        const availH = Math.max(160, (parent?.clientHeight || 600) - 24);
        const ratio = (project && project.width && project.height) ? (project.width / project.height) : (16 / 9);

        let h, w;
        if (availW / availH > ratio) {
            h = Math.round(availH);
            w = Math.round(h * ratio);
        } else {
            w = Math.round(availW);
            h = Math.round(w / ratio);
        }

        stage.style.height = h + 'px';
        stage.style.width = w + 'px';
        drawCaption();
    }
    function refresh() {
        setBusy(project?.state==='busy');
        if(!project) return;
        const translationSettings=project.translation_settings||{};
        $('translationNotes').value=translationSettings.notes||'';
        $('translationGlossary').value=translationSettings.glossary||'';
        const translationModel=translationSettings.model==='qwen3-4b-local'?'qwen3-4b':(translationSettings.model||'');
        if(translationModel&&!Array.from($('translationModel').options).some(o=>o.value===translationModel)) {
            $('translationModel').add(new Option(translationModel,translationModel));
        }
        $('translationModel').value=translationModel;
        loadTranslators();
        for(const key of styleKeys) {
            if(key==='font') for(const font of [project.style.font,...Object.values(project.style.rows||{}).map(look=>look.font)]) {
                if(font&&!Array.from($('font').options).some(o=>o.value===font)) {const gone=new Option(font, font);if(gone.dataset)gone.dataset.missing=font;$('font').add(gone);}
            }
            if(styleChecks.includes(key)) $(key).checked=!!project.style[key]; else if(project.style[key]!==undefined) $(key).value=project.style[key];
        }
        $('saveStatus').textContent=dirty?T('Saving…'):T('Saved');
        $('timingNote').textContent=({
            manual:'',
            estimated:T('Evenly spaced estimates — adjust timing while listening. These lyrics have not been aligned to the audio.'),
            automatic:T('Automatic transcription — review words and timing, especially for songs.'),
            aligned:T('Lyrics matched to audio — review timing, especially sustained notes and repeated choruses. Every word remains editable.'),
            imported:T('Imported timings — review synchronization with this video.'),
            edited:T('Review timing while listening. Word timings are editable below.')
        })[project.timing] || T('Review timing while listening.');
        sayStatus();
        offerMissingFonts();
        layerEditor.projectChanged();drawing.projectChanged();syncSoundEffect();crop.load();crop.draw();
        drawTimeline();drawList();fillSelection();drawDownloads();drawCaption();drawKaraokeSummary();drawComposition();loadBeats();
        if(toolbar?.tool()==='framing') framingTools.show();
        if(toolbar?.tool()==='curve') curveTools.show();
        document.body?.classList.toggle('has-lines',project.cues.length>0);
        $('reviewLyrics').hidden=!project.lyric_proposal;
        drawCheckButton();
        $('lyricsOffer').hidden=project.timing!=='automatic'||!project.cues.length;
        behindChanged();
    }
    function poll() {
        clearTimeout(pollTimer);
        pollTimer=setTimeout(async()=>{
            try {
                project=await api(`/api/captions/${project.id}`);
                if(project.state==='busy') {say(project.status);poll();return;}
                statusTold='';  // a job has ended, so what it says is new
                const line=current()?.id;
                await finishCompositionSubmission();
                if(line&&project.cues.some(cue=>cue.id===line)) selected=project.cues.findIndex(cue=>cue.id===line);
                if(project.width) mountVideo();
                selected=project.cues.length?Math.max(0,Math.min(selected,project.cues.length-1)):-1; refresh();
                if(pendingPreview && project.last_render && project.last_render.startsWith('check_') && project.state==='ready') {
                    $('renderVideo').src=media(project.last_render); $('renderDialog').showModal();$('renderVideo').play?.()?.catch?.(()=>{});
                }
                if(pendingExport && project.state==='ready') {
                    say(T('Your video is ready.'));
                    $('exportedLink').href=media(project.last_render||project.exports.at(-1))+'?download=1';
                    // A finished export is already in the Exports folder, so offer the folder instead of a second copy.
                    const saved=Boolean(project.last_export_path);
                    $('openExported').hidden=!saved;$('exportedLink').hidden=saved;
                    $('exportDoneText').textContent=saved?T('Your video is ready, in Exports > Captions Studio'):T('Your video is ready');
                    $('exportDone').hidden=false;$('exportDialog').showModal();
                }
                pendingPreview=pendingExport=false;
                if(project.state==='ready') {betterTools.finished();layerEditor.cutOutDone();layerEditor.follow.finished().catch(e=>say(e.message,true));}
                if(project.state==='ready' && project.lyric_proposal) showLyricReview();
                if(project.state==='ready' && project.translation_proposal) await applyTranslations();
                oneStep=false;
                if(project.state==='ready' && project.translation_check && checkRunning) showCheck();
                checkRunning=false;
                if(project.cues.length) $('getCaptions').hidden=true;
                else if(!ownLines) await offerOwnSubtitles();  // the video was still being prepared before
                await listProjects();
                if(listened&&project.state==='ready'&&project.cues.length) showFirstLine();
                listened=false;
                // "Make captions" goes on with the translation that was chosen with it.
                if(sayAfter&&project.state==='ready') say(sayAfter);
                sayAfter='';
                const next=translateNext;translateNext='';
                if(next&&project.state==='ready'&&project.cues.length) {
                    $('translation_language').value=next;$('translation_language').onchange?.();
                    await translateJob();
                } else if(translateRest&&project.state==='ready'&&!project.lyric_proposal) await translateTheRest();
                else if(checkNext&&project.state==='ready'&&canCheck()) await checkJob();
                checkNext=false;if(!project.lyric_proposal)translateRest=false;
                if(project.state==='error') undoPresses.clear();
                undoPresses.run();  // when another job follows, that one is waited for as well
            } catch(e) {undoPresses.clear();say(e.message,true);setBusy(false);}
        },1000);
    }
    function hexToRgba(hex, opacity = 100) {
        const clean = String(hex || '#0a0c14').replace('#', '');
        const full = clean.length === 3 ? clean.replace(/(.)/g, '$1$1') : clean;
        const r = parseInt(full.slice(0, 2), 16) || 0;
        const g = parseInt(full.slice(2, 4), 16) || 0;
        const b = parseInt(full.slice(4, 6), 16) || 0;
        const a = Math.max(0, Math.min(1, Number(opacity ?? 100) / 100));
        return `rgba(${r},${g},${b},${a.toFixed(2)})`;
    }
    function contrastHex(hex) {
        const clean = String(hex || '#ffdc55').replace('#', '');
        if (clean.length < 6) return '#090a0f';
        const r = parseInt(clean.slice(0, 2), 16) || 0;
        const g = parseInt(clean.slice(2, 4), 16) || 0;
        const b = parseInt(clean.slice(4, 6), 16) || 0;
        return (0.299 * r + 0.587 * g + 0.114 * b) > 150 ? '#090a0f' : '#ffffff';
    }
    function composeTextShadow(s, h) {
        const parts = [];
        const sh = h * Number(s.shadow || 0) / 360;
        if (sh > 0) parts.push(`${(sh * 0.8).toFixed(1)}px ${(sh * 1.1).toFixed(1)}px ${(sh * 0.9).toFixed(1)}px ${hexToRgba(s.shadow_color || '#000000', 82)}`);
        const glowPx = h * ANIM.glow.radius * Number(s.glow || 0);
        if (glowPx > 0) parts.push(`0 0 ${glowPx.toFixed(1)}px ${s.highlight}`);
        return parts.length ? parts.join(', ') : 'none';
    }
    function rangeBadgeText(id, val) {
        const n = Number(val);
        if (!Number.isFinite(n)) return String(val ?? '');
        if (['size', 'position', 'horizontal', 'box_width', 'background_opacity', 'visualizer_height'].includes(id)) return `${Math.round(n)}%`;
        // The sliders of the Video panel: a share of what it is, or a place.
        if (/^comp_(x|y|keyframe_end_[xy])$/.test(id)) return `${Math.round(n)}%`;
        if (/^comp_(brightness|contrast|saturation|dim|opacity|zoom|background_speed)$/.test(id)) return `${Math.round(n * 100)}%`;
        if (id === 'line_spacing') return `${n.toFixed(2).replace(/0$/, '')}x`;
        if (id === 'glow' || id === 'visualizer_sensitivity') return n.toFixed(1);
        return String(Math.round(n * 10) / 10);
    }
    function drawVisualizer() {
        const vcanvas=$('stageVisualizer');
        if(!project || !vcanvas) return;
        const s=project.style||{};
        const showVis=!!s.visualizer;
        vcanvas.hidden=!showVis;
        if(!showVis) return;
        const w=Math.max(1,$('stage').clientWidth||600), h=Math.max(1,$('stage').clientHeight||380);
        vcanvas.width=w; vcanvas.height=h;
        const vctx=vcanvas.getContext('2d');
        vctx.fillStyle=s.visualizer_color||'#bba6ff';
        vctx.globalAlpha=0.85;
        const rects=CaptionTiming.visualizerBars(project.peaks,project.duration,video.currentTime,w,h,s);
        rects.forEach(([x1,y1,x2,y2])=>vctx.fillRect(x1,y1,Math.max(1,x2-x1),Math.max(1,y2-y1)));
    }
    /** Whether a caption's rows come from the app, which places them as in the export: background plates, translations, own places and so on. */
    const wantsRows=(cue,s,h)=>Boolean(cue.style_override||s.layout_enabled||s.romanize||s.background||s.word_box||s.track_mode&&s.track_mode!=='original'||needsRows(cue.text,s,h));
    /* Rows take a moment to come. So they are asked for before their line begins, and a line never shows in another look until they are here. */
    const AHEAD=3,LOOK_AHEAD_EVERY=200,ROWS_KEPT=300,ROWS_AT_ONCE=2;
    const rowsFound=new Map(),rowsAsked=new Set(),aheadFailed=new Set();  // by everything that the rows depend on
    let rowsWanted='',rowsFailed='',rowsBefore=null,drawnPlain='',lookedAhead=0;
    const rowsKey=(cue,s)=>JSON.stringify([project.id,cue,s,project.width,project.height,project.cues.some(c=>KANA.test(c.text)),ownFonts.has(s.font)]);
    const lineName=cue=>project.id+' '+cue.id;
    function askRows(key,cue,s,ahead=false) {
        if(rowsFound.has(key)||rowsAsked.has(key)||rowsAsked.size>=ROWS_AT_ONCE||ahead&&aheadFailed.has(key)) return;
        rowsAsked.add(key);
        api(`/api/captions/${project.id}/layout`,'POST',{cue,style:s,editor_preview:true}).then(({rows})=>{
            if(rowsFound.size>=ROWS_KEPT) rowsFound.delete(rowsFound.keys().next().value);
            rowsFound.set(key,{rows:rows||[],style:JSON.parse(key)[2]});
        },error=>{
            if(key!==rowsWanted) {if(aheadFailed.size>=ROWS_KEPT) aheadFailed.clear();aheadFailed.add(key);return;}
            rowsFailed=key;say(error.message,true);
        }).then(()=>{rowsAsked.delete(key);if(key===rowsWanted) drawCaption();});
    }
    /** Ask for the rows of the next lines. */
    function lookAhead(time,h) {
        const now=clockNow();
        if(now-lookedAhead<LOOK_AHEAD_EVERY||rowsWanted&&!rowsFound.has(rowsWanted)&&rowsFailed!==rowsWanted) return;
        lookedAhead=now;
        for(const cue of project.cues.filter(c=>c.start>time).slice(0,AHEAD)) {
            const s=styleOf(project.style,cue);
            if(wantsRows(cue,s,h)) askRows(rowsKey(cue,s),cue,s,true);
        }
    }
    /** The rows a line had before its look was changed, moved and sized as the look is now. */
    function rowsMeanwhile({rows,style},s) {
        return rows.map(row=>{
            const was=rowStyle(style,row.track),now=rowStyle(s,row.track),larger=now.size/was.size||1,far=key=>(Number(now[key])-Number(was[key]))/100||0;
            return {...row,x:row.x+far('horizontal')*project.width,y:row.y+far('position')*project.height,size:row.size*larger,width:row.width*larger,color:now.color};
        });
    }
    function drawSharedLayout(box,content,cue,s,h){
        const key=rowsKey(cue,s),found=rowsFound.get(key),line=lineName(cue);
        let rows=found?.rows;
        rowsWanted=key;
        if(found) rowsBefore={line,...found};
        else if(rowsFailed===key) rows=[];
        else {
            askRows(key,cue,s);
            if(rowsBefore?.line===line) rows=rowsMeanwhile(rowsBefore,s);
            else {
                Object.assign(box.style,{left:'6%',width:'88%',height:'auto',whiteSpace:''});
                if(drawnPlain!==line) content.style.visibility='hidden';  // nothing, sooner than the line in a wrong place
                return;
            }
        }
        drawnPlain='';
        box.replaceChildren();Object.assign(box.style,{left:'0',width:'100%',top:'0',lineHeight:'',height:'100%',transform:'none',opacity:'1',filter:'none'});
        function appendFontRuns(node,text,offset,runs){
            if(!runs){node.textContent=text;return;}
            let cursor=0;
            for(const run of runs){
                const from=Math.max(offset,cursor),to=Math.min(offset+text.length,cursor+run.text.length);
                if(to>from){const span=document.createElement('span');span.style.fontFamily=JSON.stringify(run.font);span.textContent=text.slice(from-offset,to-offset);node.append(span);}
                cursor+=run.text.length;
            }
        }
        const whole=s;
        for(const row of rows){
            const s=rowStyle(whole,row.track);
            const line=document.createElement('div');line.dataset.track=row.track;const xShift=row.alignment==='left'?'0':row.alignment==='right'?'-100%':'-50%';
            const rowPadding=s.background?h*(s.box_padding||0)/100:0;
            const originX=row.alignment==='left'?`${rowPadding}px`:row.alignment==='right'?`calc(100% - ${rowPadding}px)`:'50%';
            Object.assign(line.style,{position:'absolute',left:(row.x/project.width*100)+'%',top:(row.y/project.height*100)+'%',
                transformOrigin:`${originX} calc(100% - ${rowPadding}px)`,
                boxSizing:'content-box',width:s.background?h*row.width/project.height+'px':'max-content',
                transform:`translate(${xShift},-100%)`,fontFamily:fontStack({font:row.font,greek_match:whole.greek_match||row.font!==whole.font}),fontSize:h*row.size/100+'px',whiteSpace:'pre',lineHeight:'1',marginLeft:s.background?(row.alignment==='left'?-1:row.alignment==='right'?1:0)*h*(s.box_padding||0)/100+'px':'0',marginTop:s.background?h*(s.box_padding||0)/100+'px':'0',
                letterSpacing:h*(row.letter_spacing??s.letter_spacing??0)/100+'px',color:row.color,textAlign:row.alignment,
                webkitTextStroke:`${2*h*(s.outline??2)/360}px ${s.outline_color||'#000000'}`,textShadow:composeTextShadow(s,h),
                background:s.background?hexToRgba(s.background_color||'#0a0c14',s.background_opacity??78):'transparent',padding:s.background?h*(s.box_padding||0)/100+'px':'0',borderRadius:h*(s.box_radius||0)/100+'px'});
            if(row.pending){
                // Editor-only: unapproved translations stay visible but dimmed; exports omit them.
                line.classList.add?.('pendingTranslation');
                Object.assign(line.style,{opacity:'.45',fontStyle:'italic',outline:'1px dashed rgba(255,214,10,.75)',outlineOffset:'3px'});
                line.title=T('Needs review: not included in exports until you Keep it.');
            }
            const elapsed=video.currentTime-cue.start,remaining=cue.end-video.currentTime;
            const anim=s.animation==='pop_in'?'pop':s.animation, tw=ANIM.typewriter;
            if(anim==='fade')line.style.opacity=String(Math.max(0,Math.min(1,elapsed/ANIM.fade.duration,remaining/ANIM.fade.duration)));
            if((anim==='pop'||anim==='zoom_in'||anim==='bounce')&&elapsed<ANIM[anim].duration)line.style.transform+=` scale(${CaptionTiming.entranceScale(anim,elapsed,ANIM)})`;
            if(anim==='blur_in'&&elapsed<ANIM.blur_in.duration)line.style.filter=`blur(${(h*ANIM.blur_in.max_blur*(1-Math.max(0,elapsed)/ANIM.blur_in.duration)).toFixed(1)}px)`;
            if(anim==='slide_up'&&elapsed<ANIM.slide_up.duration)line.style.marginTop=(rowPadding+h*ANIM.slide_up.offset*(1-Math.max(0,elapsed)/ANIM.slide_up.duration))+'px';
            if(row.words.length){
                let wordOffset=0;
                row.words.forEach((w,i)=>{if(anim==='typewriter'&&w.start>video.currentTime)return;if(i)line.append(' ');const word=document.createElement('span');word.textContent=w.text;
                    if(anim==='typewriter'&&video.currentTime<w.end){const chars=Array.from(w.text);word.textContent=chars.slice(0,Math.max(1,Math.ceil(chars.length*(video.currentTime-w.start)/(Math.max(tw.min_word,w.end-w.start)*tw.word_reveal)))).join('');}
                    const active=w.start<=video.currentTime&&video.currentTime<w.end;
                    if(active&&s.word_box){
                        const wb=ANIM.word_box;
                        Object.assign(word.style,{display:'inline-block',backgroundColor:s.highlight,color:contrastHex(s.highlight),
                            borderRadius:wb.radius+'em',padding:`${wb.pad_y}em ${wb.pad_x}em`,webkitTextStroke:'0px transparent',textShadow:'none'});
                    } else if(s.cumulative?video.currentTime>=w.start:s.karaoke&&active)word.style.color=s.highlight;
                    if(active&&s.word_pop)Object.assign(word.style,{display:'inline-block',transform:`scale(${ANIM.word_pop.scale})`});
                    const start=row.text.indexOf(w.text,wordOffset);wordOffset=start+w.text.length;
                    const visibleText=word.textContent;word.textContent='';appendFontRuns(word,visibleText,start,row.runs);
                    line.append(word);});
            }else {let text=row.text;if(anim==='typewriter'){const chars=Array.from(row.text),d=Math.min(cue.end-cue.start,Math.max(tw.min_duration,chars.length*tw.char_duration));text=chars.slice(0,Math.max(1,Math.ceil(chars.length*elapsed/d))).join('');}appendFontRuns(line,text,0,row.runs);}
            box.append(line);
        }
    }
    function drawCaption() {
        const box=$('caption');box.replaceChildren();
        if(!project) return;
        drawVisualizer();
        const shownAt=CaptionLayers.drawnSecond(video.currentTime,project.duration);
        let cue=project.cues.find(c=>c.start<=shownAt && c.end>shownAt);
        const s=styleOf(project.style,cue), h=$('stage').clientHeight||380;
        const baked=project.composition||{};
        const fxAlreadyBaked = baked.fx_baked !== false && (baked.video_filter !== undefined || baked.vignette !== undefined);
        const activeFilter = (!fxAlreadyBaked || (s.video_filter||'none')!==(baked.video_filter||'none')) ? (s.video_filter||'none') : 'none';
        const rgbShift = (!fxAlreadyBaked ? (s.chromatic > 0) : ((s.chromatic||0)!==(baked.chromatic||0) && s.chromatic>0)) ? ` drop-shadow(-${Math.max(1,Math.round(s.chromatic/2))}px 0 0 rgba(255,0,80,.55)) drop-shadow(${Math.max(1,Math.round(s.chromatic/2))}px 0 0 rgba(0,220,255,.55))` : '';
        // The filter's colours come from the export's own table. Only what is about places, such as a soft blur, is imitated here.
        const exact=filterFor(activeFilter),wide=$('stage').clientWidth/(project.width||1080);
        const places={beauty:`blur(${(2*wide).toFixed(2)}px)`,dreamy:`blur(${(1.2*wide).toFixed(2)}px)`,vhs:'drop-shadow(2px 0 0 rgba(255,0,80,0.5)) drop-shadow(-2px 0 0 rgba(0,242,234,0.5))'};
        video.filter=exact;
        video.style.filter = (((exact?places:cssVideoFilters)[activeFilter]||'')+rgbShift).trim();
        video.style.borderRadius = activeFilter === 'fisheye' ? '28px' : '';
        video.style.transform = activeFilter === 'fisheye' ? 'scale(1.05)' : '';
        const vig=$('stageVignette');
        if(vig) {vig.hidden = !(s.vignette || activeFilter==='vintage' || activeFilter==='dramatic');person.corners(vig);}
        const compSet=project.studio?.settings||project.composition||{};
        const now = clockNow();
        let previewElapsed = animPreviewStart > 0 ? (now - animPreviewStart) / 1000 : null;
        let isPreviewing = previewElapsed !== null && previewElapsed < 1.35;
        if (!video.paused && isPreviewing) {
            animPreviewStart = 0;
            animPreviewType = null;
            isPreviewing = false;
            previewElapsed = null;
        } else if (!isPreviewing && animPreviewStart > 0) {
            animPreviewStart = 0;
            animPreviewType = null;
        }

        const activeAnim = isPreviewing ? (animPreviewType || s.animation || 'none') : (s.animation || 'none');

        if (isPreviewing && !cue) {
            cue = current() || project.cues[0] || {
                text: T('Preview Lyrics Animation'),
                start: 0,
                end: 2.5,
                words: [
                    { start: 0.0, end: 0.6, text: T('Preview') },
                    { start: 0.6, end: 1.4, text: T('Lyrics') },
                    { start: 1.4, end: 2.3, text: T('Animation') }
                ]
            };
        }

        // Same constants and curves as the ASS export (static/anim_constants.json).
        let animTransform='translateY(-100%)', animOpacity='1', animFilter='none';
        const shownAnim=activeAnim==='pop_in'?'pop':activeAnim;
        if(cue && shownAnim && shownAnim!=='none') {
            const animElapsed = isPreviewing ? previewElapsed : Math.max(0, video.currentTime - cue.start);
            const animRemain = isPreviewing ? Math.max(0, 1.35 - previewElapsed) : Math.max(0, cue.end - video.currentTime);
            if(shownAnim==='fade') {
                animOpacity=String(Math.max(0,Math.min(1, animElapsed/ANIM.fade.duration, animRemain/ANIM.fade.duration)));
            } else if((shownAnim==='pop'||shownAnim==='zoom_in'||shownAnim==='bounce') && animElapsed < ANIM[shownAnim].duration) {
                animTransform=`translateY(-100%) scale(${CaptionTiming.entranceScale(shownAnim,animElapsed,ANIM).toFixed(3)})`;
            } else if(shownAnim==='blur_in' && animElapsed < ANIM.blur_in.duration) {
                const blurPx=h*ANIM.blur_in.max_blur*(1-animElapsed/ANIM.blur_in.duration);
                animFilter=`blur(${blurPx.toFixed(1)}px)`;
            } else if(shownAnim==='slide_up' && animElapsed < ANIM.slide_up.duration) {
                const dy=h*ANIM.slide_up.offset*(1-animElapsed/ANIM.slide_up.duration);
                animTransform=`translateY(calc(-100% + ${dy.toFixed(1)}px))`;
            }
        }
        Object.assign(box.style,{fontFamily:fontStack({...s,font:lineFont(cue?.text||'',s.font)}),fontSize:h*s.size/100+'px',color:s.color,
            top:s.position+'%',webkitTextStroke:`${2*h*s.outline/360}px ${s.outline_color||'#000000'}`,
            transform:animTransform,opacity:animOpacity,filter:animFilter,textShadow:composeTextShadow(s,h)});
        if(isPreviewing && cue) {
            $('playingCaption').textContent = T('Previewing animation: {name}',{name:$('animation').selectedOptions?.[0]?.textContent||activeAnim})+' · '+cue.text;
        } else {
            $('playingCaption').textContent=cue ? T('Playing: {text}',{text:cue.text}) : '';
        }
        if(!cue) {rowsWanted='';lookAhead(shownAt,h);layBehind(box,s);return;}
        const content=document.createElement('span'),byWord=!!cue.words?.length&&!!(s.karaoke||s.cumulative||s.word_pop||s.word_box||s.animation==='typewriter'),shown=inLines(cue.text,s,byWord);
        content.style.background=s.background?hexToRgba(s.background_color||'#0a0c14',s.background_opacity??78):'transparent';
        if(s.background) Object.assign(content.style,{padding:'.14em .45em',borderRadius:'.28em',boxDecorationBreak:'clone',webkitBoxDecorationBreak:'clone'});

        const isTypewriter = (activeAnim === 'typewriter');
        let effectiveTime = video.currentTime;
        if(isPreviewing && isTypewriter && cue) {
            const cueSpan = Math.max(0.5, (cue.end || 2.5) - (cue.start || 0));
            const frac = Math.min(1, Math.max(0, previewElapsed / 1.15));
            effectiveTime = (cue.start || 0) + frac * cueSpan;
        }

        if(cue.words?.length) {
            const separators = shown.match(/\s+/g) || [];
            let isTypingActive = false;

            cue.words.forEach((w,i)=>{
                if(isTypewriter && w.start > effectiveTime) {
                    return;
                }
                if(i > 0) {
                    const prevWord = cue.words[i - 1];
                    if(!isTypewriter || prevWord.start <= effectiveTime) {
                        content.append(separators[i - 1] || ' ');
                    }
                }
                const span=document.createElement('span');
                const isWordActive = w.start <= effectiveTime && effectiveTime < w.end;
                const isWordLit = s.cumulative ? (effectiveTime >= w.start) : (isWordActive && s.karaoke);

                let wordText = w.text;
                if(isTypewriter && isWordActive) {
                    isTypingActive = true;
                    const wElapsed = Math.max(0, effectiveTime - w.start);
                    const wDur = Math.max(ANIM.typewriter.min_word, w.end - w.start);
                    const charProgress = Math.min(1, Math.max(0, wElapsed / (wDur * ANIM.typewriter.word_reveal)));
                    const letters = Array.from(w.text);
                    const charsToShow = Math.max(1, Math.min(letters.length, Math.ceil(letters.length * charProgress)));
                    wordText = letters.slice(0, charsToShow).join('');
                }

                span.textContent=wordText;
                if(isWordActive && s.word_box) {
                    const wb=ANIM.word_box;
                    Object.assign(span.style,{display:'inline-block',backgroundColor:s.highlight,color:contrastHex(s.highlight),
                        borderRadius:wb.radius+'em',padding:`${wb.pad_y}em ${wb.pad_x}em`,webkitTextStroke:'0px transparent',textShadow:'none'});
                } else if(isWordLit) {
                    span.style.color=s.highlight;
                }
                if(isWordActive && s.word_pop) {
                    Object.assign(span.style,{display:'inline-block',transform:`scale(${ANIM.word_pop.scale})`});
                }
                content.append(span);
            });

            // The blinking cursor is an editor hint for the animation demo only; exports never draw it.
            if(isPreviewing && isTypewriter && (isTypingActive || (cue.words.length > 0 && effectiveTime < cue.words[0].start))) {
                const cursor = document.createElement('span');
                cursor.className = 'typewriterCursor';
                cursor.textContent = '▎';
                cursor.style.color = s.highlight || '#fff';
                content.append(cursor);
            }
        } else {
            let displayText = shown;
            let showCursor = false;
            if(isTypewriter) {
                let frac;
                if(isPreviewing) {
                    frac = Math.min(1, previewElapsed / 1.15);
                } else {
                    const elapsed = Math.max(0, video.currentTime - cue.start);
                    const typeDur = Math.min(cue.end - cue.start, Math.max(ANIM.typewriter.min_duration, (cue.text || '').length * ANIM.typewriter.char_duration));
                    frac = Math.min(1, elapsed / typeDur);
                }
                const visibleCount = Math.max(1, Math.min(cue.text.length, Math.ceil(frac * cue.text.length)));
                displayText = shown.slice(0, visibleCount);
                if(isPreviewing && visibleCount < cue.text.length) showCursor = true;
            }
            content.textContent = displayText;
            if(showCursor) {
                const cursor = document.createElement('span');
                cursor.className = 'typewriterCursor';
                cursor.textContent = '▎';
                cursor.style.color = s.highlight || '#fff';
                content.append(cursor);
            }
        }
        box.append(content);
        spaceLines(box,content,s,h*s.size/100,byWord);
        // Background plates and active-word boxes use the shared server layout so rounded boxes match the export.
        if(wantsRows(cue,s,h)) drawSharedLayout(box,content,cue,s,h);
        else {
            rowsWanted='';rowsBefore=null;drawnPlain=lineName(cue);
            Object.assign(box.style,{left:'6%',width:'88%',height:'auto',whiteSpace:ruler?'pre':''});
            // A word wider than the box stands out as far on the left as on the right, as in the export.
            const over=box.scrollWidth-box.clientWidth;
            if(over>1) Object.assign(content.style,{display:'block',margin:`0 ${-over/2}px`});
        }
        layBehind(box,s);
        lookAhead(shownAt,h);
    }
    /** Rows that lie behind the person are shown under the cut-out, as a copy. The rows themselves stay where they can be pressed, unseen. */
    function layBehind(box,s) {
        const under=$('captionBehind'),kinds=under&&!$('stagePerson').hidden?CaptionPerson.rowsBehind(s,rowStyle):[];
        if(!under) return;
        under.hidden=!kinds.length;
        if(!kinds.length) {under.replaceChildren();person.covered(null);return;}
        const copyOf=box.cloneNode(true),rows=node=>[...node.querySelectorAll('[data-track]')];
        copyOf.id='';copyOf.className='captionCopy';under.replaceChildren(copyOf);
        // Without rows of their own the whole caption is the lyrics.
        const parts=rows(box).length?rows(box).map((row,index)=>[row,rows(copyOf)[index],kinds.includes(row.dataset.track)]):[[box.firstElementChild,copyOf.firstElementChild,true]];
        let hidden=null;
        for(const [own,twin,behind] of parts) {
            if(!own||!twin) continue;
            (behind?own:twin).style.opacity='0';
            if(behind&&video.paused) hidden=Math.max(hidden??0,video.covers(own.getBoundingClientRect())??0);
        }
        if(video.paused) person.covered(hidden);
    }
    function drawTranslationReview(c) {
        const lang=project?.style?.translation_language||'en';
        const state=c?CaptionTiming.translationState(c,lang,project.style):{};
        const box=$('translationReviewBox');
        if(box){
            const need=c?needOf(c):'',missing=need==='missing';
            box.hidden=!state.pending&&!missing;
            $('keepTranslation').hidden=missing;$('retranslateLine').textContent=missing?T('Translate'):T('Translate again');
            if(!box.hidden){
                $('translationReviewText').textContent=missing?T('This line has no translation yet, so the video shows only the original.')
                    :state.entry.status==='stale'?T('This translation was made for other words: the line changed after it. It stays out of the video until you translate the line again or keep it.')
                    :[T('The app is not sure about this translation. It stays out of the video until you keep it, change it or translate the line again.'),translateMessage(state.entry.note)].filter(Boolean).join(' ');
            }
            $('timingReviewBox').hidden=c?.karaoke?.state!=='review';
            if(c?.karaoke?.state==='review')$('timingReviewText').textContent=translateMessage(c.karaoke.note)||T('Listen and check the timing.');
        }
        const note=$('duplicateNote');
        if(note){
            const duplicate=Boolean(c&&state.hasText&&state.entry.status==='approved'&&project.style.track_mode==='both'&&project.style.hide_duplicate_translation!==false
                &&CaptionTiming.sameWords(state.entry.text,c.text));
            note.hidden=!duplicate;
            if($('showDuplicateTranslation'))$('showDuplicateTranslation').checked=Boolean(c?.show_duplicate_translation);
        }
        drawVersion(c);drawCheckButton();
    }
    /* The other model's translation of a line, kept only until the page closes. */
    const versions=new Map();
    let versionLoading=null,secondModel=null,secondAsked='';
    /** Ask once per project and language whether a second model is installed. This loads no model. */
    async function findSecondModel(lang) {
        const id=project.id,asked=`${id} ${lang}`;if(secondAsked===asked)return;
        secondAsked=asked;secondModel=null;
        const {model}=await api(`/api/captions/${id}/another-version?language=${lang}`).catch(()=>({}));
        if(project?.id===id&&secondAsked===asked){secondModel=model||null;drawVersion(current());}
    }
    const versionKey=(c,lang)=>JSON.stringify([c.id,lang,c.text]);
    function drawVersion(c) {
        const lang=project?.style?.translation_language||'en',state=c?CaptionTiming.translationState(c,lang,project.style):{};
        const offer=Boolean(secondModel&&state.hasText&&!state.duplicate),key=c&&versionKey(c,lang),found=offer&&versions.get(key);
        $('versionBox').hidden=!found;
        if(found){$('versionFrom').textContent=found.from;$('versionText').textContent=found.text;}
        $('anotherVersion').hidden=!offer||Boolean(found);
        $('anotherVersion').disabled=!c||busy||Boolean(versionLoading);
        $('anotherVersion').textContent=versionLoading&&versionLoading===key?T('Loading the other model…'):T('Another version');
        if(state.hasText)findSecondModel(lang);
    }
    /** Moving a focused field makes the browser fire its change event halfway through a redraw, so finish it first. */
    function finishTyping() {
        const field=document.activeElement;
        if(field&&$('selection').contains?.(field)) field.blur();
    }
    function select(index,seek=true) {
        if(index!==selected) finishTyping();
        selected=index;switchDock('style');
        drawList();fillSelection();drawTimeline();drawCaption();
        listRows.find(r=>r.index===selected)?.row.scrollIntoView?.({block:'nearest'});
        if(seek&&current()&&Number.isFinite(current().start)) video.currentTime=Math.max(0,Math.min(project.duration,current().start+.01));
    }
    /* The caption list is edited in place: the one editor node lives inside the selected row. Rows are reused so
       that a redraw never takes the cursor away from someone who is typing. */
    let listRows=[];
    function captionRow() {
        const row=document.createElement('div');row.className='cue';
        const time=document.createElement('button');time.type='button';time.className='cueTime';
        const body=document.createElement('div');body.className='cueBody';
        const text=document.createElement('p');text.className='cueText';
        const roman=document.createElement('p');roman.className='cueRoman';
        const trans=document.createElement('p');trans.className='cueTranslation';
        const need=document.createElement('div');need.className='cueNeed';
        const why=document.createElement('strong'),fix=document.createElement('button'),right=document.createElement('button'),note=document.createElement('small');
        fix.type=right.type='button';right.textContent=T('Looks right');need.append(why,fix,right,note);
        body.append(text,roman,trans,need);row.append(time,body);
        const parts={row,time,body,text,roman,trans,need,why,fix,right,note,index:-1,key:''};
        fix.onclick=act(()=>fixNeed(project.cues[parts.index]));
        right.onclick=()=>timingIsRight(project.cues[parts.index]);
        const open=(field)=>{if(parts.index===selected&&row.className.includes('active')&&!field)return;select(parts.index);if(field)focusEnd(field);};
        time.onclick=()=>select(parts.index);
        text.onclick=()=>open('text');
        roman.onclick=()=>open('romanText');
        trans.onclick=()=>open('sideTranslationText');
        return parts;
    }
    /* Lines that need a person say so in words, with the button that fixes it. The bar above the list counts them. */
    const NEEDS={missing:[T('Not translated'),T('Translate')],old:[T('Old translation'),T('Translate again')],
        unsure:[T('Maybe wrong'),T('Keep it')],timing:[T('Check timing'),T('Listen')]};
    const needOf=c=>CaptionTiming.lineNeed(c,lineLanguage(),CaptionTiming.wantsTranslation(project?.cues,lineLanguage(),project?.style));
    /** Lines the translator can fix by itself. A translation somebody wrote is locked, and stays theirs. */
    const untranslated=()=>project.cues.filter(c=>['missing','old'].includes(needOf(c))&&!c.translations?.[lineLanguage()]?.locked).map(c=>c.id);
    async function fixNeed(c) {
        if(!c||busy)return;
        const need=needOf(c);
        select(project.cues.indexOf(c));
        if(need==='missing'||need==='old')await translateLine();
        else if(need==='unsure')$('keepTranslation').onclick();
        else if(need==='timing')await listenToLine(c);
    }
    async function listenToLine(c) {$('loop').checked=false;lyricListenEnd=c.end;video.currentTime=c.start;await startVideo();}
    function drawNeeds() {
        const count=(project?.cues||[]).filter(needOf).length,open=count?untranslated().length:0;
        $('needBar').hidden=!count;
        $('needText').textContent=Tn(count,'{count} line needs you','{count} lines need you');
        $('needTranslate').hidden=!open;$('needTranslate').textContent=open===count?T('Translate them'):T('Translate {count}',{count:open});
        $('needTranslate').classList.toggle('primary',Boolean(open));
    }
    $('needTranslate').onclick=act(async()=>{const ids=untranslated();if(ids.length&&!busy)await translateJob(ids);});
    $('needNext').onclick=()=>{
        const total=project?.cues.length||0;
        for(let n=1;n<=total;n++) {
            const i=(Math.max(-1,selected)+n)%total;
            if(needOf(project.cues[i])) {if($('cueSearch').value)$('cueSearch').value='';select(i);return;}
        }
    };
    $('timingListen').onclick=act(()=>current()&&listenToLine(current()));
    const timingIsRight=c=>{if(c)edit(()=>{c.karaoke={...c.karaoke,state:'checked',note:'Reviewed manually'};});};
    $('timingRight').onclick=()=>timingIsRight(current());
    function focusEnd(id) {
        const field=$(id);field?.focus?.();
        if(field?.setSelectionRange) field.setSelectionRange(field.value.length,field.value.length);
    }
    function growEditor() {
        for(const id of ['text','romanText','sideTranslationText']) {
            const field=$(id);if(!field?.style||!field.scrollHeight) continue;
            field.style.height='auto';field.style.height=field.scrollHeight+'px';
        }
    }
    const shortTime=t=>`${Math.floor(t/60)}:${String(Math.floor(t%60)).padStart(2,'0')}`;
    let translationSetup=null, translationModelsLoaded='', translationModelsPending=null;
    const languageName=code=>[...($('translation_language').options||[])].find(o=>o.value===code)?.textContent||code;
    /* Romanized lines come from the server's rules, so the list, the preview and the video always agree. */
    const romanLines=new Map();
    const ROMAN_SCRIPT=/[\u3131-\u3163\uac00-\ud7a3\u0370-\u03ff\u1f00-\u1fff]/;
    let romanLoading=false;
    async function loadRomanLines() {
        const lines=[...new Set((project?.cues||[]).map(c=>c.text.trim()).filter(t=>ROMAN_SCRIPT.test(t)&&!romanLines.has(t)))];
        if(romanLoading||!lines.length)return;
        romanLoading=true;
        try {
            const data=await api('/api/captions/romanize','POST',{lines});
            lines.forEach((t,i)=>romanLines.set(t,data.lines[i]));
        } catch(e) {say(e.message,true);return;} finally {romanLoading=false;}
        drawList();drawRoman(current());drawTimeline();
    }
    const romanLine=c=>c.romanized?.source===c.text.trim()&&c.romanized.text||romanLines.get(c.text.trim())||'';
    function drawRoman(c) {
        const shown=Boolean(c&&project.style.romanize&&ROMAN_SCRIPT.test(c.text));
        $('romanText').hidden=!shown;
        if(shown&&document.activeElement!==$('romanText'))$('romanText').value=romanLine(c);
        growEditor();
    }
    function drawList() {
        const list=$('cueList'),cues=project?.cues||[];
        const romanizable=cues.some(c=>ROMAN_SCRIPT.test(c.text)),romanOn=Boolean(romanizable&&project.style.romanize);
        $('romanizeRow').hidden=!romanizable;
        if(romanOn)loadRomanLines();
        const q=String($('cueSearch')?.value||'').trim().toLowerCase(),lang=project?.style?.translation_language||'en';
        const shown=cues.map((c,i)=>[c,i]).filter(([c,i])=>!q||i===selected||c.text.toLowerCase().includes(q)
            ||Object.values(c.translations||{}).some(tr=>String(tr?.text||'').toLowerCase().includes(q)));
        const before=listRows.length;
        while(listRows.length<shown.length) listRows.push(captionRow());
        listRows.length=shown.length;
        const editor=$('selection');
        if(before!==shown.length||list.children.length!==shown.length) {
            // The line editor sits inside a row. Take it out before that row goes, or it leaves the page with it.
            if(list.contains?.(editor)&&!listRows.some(r=>r.body===editor.parentElement)) {finishTyping();list.before(editor);}
            list.replaceChildren(...listRows.map(r=>r.row));
        }
        let editorPlaced=false;
        shown.forEach(([c,i],n)=>{
            const parts=listRows[n],active=i===selected,state=CaptionTiming.translationState(c,lang,project.style),need=needOf(c);
            parts.index=i;
            parts.row.className='cue'+(active?' active':'')+(need?' needs':'');
            parts.need.hidden=!need;if(need)[parts.why.textContent,parts.fix.textContent]=NEEDS[need];
            parts.right.hidden=parts.note.hidden=need!=='timing';parts.note.textContent=need==='timing'?translateMessage(c.karaoke.note)||'':'';
            parts.time.textContent=shortTime(c.start);
            parts.time.title=T('{start} to {end}',{start:fmt(c.start),end:fmt(c.end)});
            parts.text.textContent=c.text;
            parts.roman.textContent=romanOn&&ROMAN_SCRIPT.test(c.text)?romanLine(c):'';parts.roman.hidden=!parts.roman.textContent;
            parts.trans.textContent=state.hiddenDuplicate?T('Already in {language}',{language:languageName(lang)}):state.hasText?state.entry.text:T('Add a translation');
            parts.trans.hidden=need==='missing';
            parts.trans.classList?.toggle('empty',!state.hasText||state.hiddenDuplicate);
            if(active){editorPlaced=true;if(editor.parentElement!==parts.body){finishTyping();parts.body.append(editor);}}
        });
        editor.hidden=!editorPlaced;
        drawNeeds();
        $('cueCountBadge').textContent=q?T('{number} of {total}',{number:shown.length,total:cues.length}):Tn(cues.length,'{count} line','{count} lines');
        document.body?.classList.toggle('has-lines',cues.length>0);
        growEditor();
    }
    /** Mark the line being sung and keep it in view while the video plays. */
    let playingRow=null;
    function followPlayback() {
        const t=video.currentTime,index=project.cues.findIndex(c=>c.start<=t&&c.end>t);
        const parts=index<0?null:listRows.find(r=>r.index===index);
        if(parts?.row!==playingRow) {
            playingRow?.classList?.toggle('now',false);
            playingRow=parts?.row||null;
            playingRow?.classList?.toggle('now',true);
            if(!video.paused) playingRow?.scrollIntoView?.({block:'nearest'});
        }
        const scroll=$('timelineScroll'),width=$('timeline').clientWidth;
        if(!video.paused&&width>scroll.clientWidth+4) {
            const x=t/project.duration*width;
            if(x<scroll.scrollLeft||x>scroll.scrollLeft+scroll.clientWidth*.9) scroll.scrollLeft=x-scroll.clientWidth*.1;
        }
    }
    function syncRangeBadges() {
        for(const key of styleNumbers){
            const el=$(key), b=el?.nextElementSibling;
            if(b?.classList?.contains('rangeVal')) b.textContent=rangeBadgeText(key, el.value);
        }
        for(const el of document.querySelectorAll('.settingsPanel .slide input[id^="comp_"]')) {
            const b=el.nextElementSibling;
            if(b?.classList?.contains('rangeVal')) b.textContent=rangeBadgeText(el.id, el.value);
        }
    }
    function fillSelection() {
        const c=current();
        if(project){
            const effective=seenStyle();
            for(const key of styleKeys){
                if(styleChecks.includes(key))$(key).checked=!!effective[key];
                else if(effective[key]!==undefined)$(key).value=effective[key];
            }
            // Words behind a person are read past the person, so they can be much larger.
            $('size').max=effective.behind?30:Math.max(12,Number(effective.size)||0);$('size').value=effective.size;
            syncRangeBadges();
            showRow();
        }
        const tr=c?.translations?.[project?.style.translation_language||'en'];
        $('sideTranslationText').value=tr?.text??'';
        drawRoman(c);
        for(const b of document.querySelectorAll('[data-track]')) {
            b.classList.toggle('active',b.dataset.track===(project?.style?.track_mode||'original'));
            b.setAttribute('aria-pressed',String(b.dataset.track===(project?.style?.track_mode||'original')));
        }
        drawTranslationReview(c);
        $('lineReview').textContent=translateMessage(c?.karaoke?.note) || (c?.words?.length ? T('Drag a word to change when it lights up.') : T('This line has no word timing yet.'));
        $('text').value=c?.text||'';$('start').value=c?.start.toFixed(2)||'';$('end').value=c?.end.toFixed(2)||'';
        for(const node of document.querySelectorAll('[data-line-tools] textarea,[data-line-tools] input,[data-line-tools] button')) node.disabled=!c||busy;
        $('words').replaceChildren();
        growEditor();
        const lane=$('wordLane');lane.replaceChildren();lane.hidden=!c?.words?.length;
        if(c)for(const [index,w] of (c.words||[]).entries()){
            const block=document.createElement('button');block.type='button';block.className='wordTimingBlock';block.textContent=w.text;
            block.style.left=((w.start-c.start)/(c.end-c.start)*100)+'%';block.style.width=((w.end-w.start)/(c.end-c.start)*100)+'%';
            block.title=T('Drag center to move, edges to resize. Arrow keys move by 0.02 seconds.');
            block.onkeydown=act(event=>{if(!['ArrowLeft','ArrowRight'].includes(event.key))return;event.preventDefault();event.stopPropagation();
                const delta=event.key==='ArrowLeft'?-.02:.02;
                timingEdit(()=>{const a=w.start+delta,b=w.end+delta;if(a<(c.words[index-1]?.end??c.start)||b>(c.words[index+1]?.start??c.end))throw Error(T('Words must stay in order.'));w.start=a;w.end=b;});});
            block.onpointerdown=event=>{
                if(busy)return;event.preventDefault();const rect=block.getBoundingClientRect(),area=lane.getBoundingClientRect();
                const mode=event.clientX-rect.left<8?'start':rect.right-event.clientX<8?'end':'move';
                const startX=event.clientX,a=w.start,b=w.end,min=c.words[index-1]?.end??c.start,max=c.words[index+1]?.start??c.end;
                let nextA=a,nextB=b;block.setPointerCapture(event.pointerId);
                block.onpointermove=e=>{const delta=(e.clientX-startX)/area.width*(c.end-c.start);
                    if(mode==='start')nextA=Math.max(min,Math.min(b-.01,a+delta));
                    else if(mode==='end')nextB=Math.min(max,Math.max(a+.01,b+delta));
                    else {nextA=Math.max(min,Math.min(max-(b-a),a+delta));nextB=nextA+b-a;}
                    block.style.left=((nextA-c.start)/(c.end-c.start)*100)+'%';block.style.width=((nextB-nextA)/(c.end-c.start)*100)+'%';};
                block.onpointerup=()=>{block.onpointermove=null;block.onpointerup=null;
                    timingEdit(()=>{w.start=nextA;w.end=nextB;c.karaoke={state:'edited',note:'Word timings adjusted. Listen to verify.'};});};
                block.onpointercancel=()=>{block.onpointermove=null;block.onpointerup=null;fillSelection();};
            };
            lane.append(block);
        }
        (c?.words||[]).forEach((w,i)=>{
            const row=document.createElement('div');row.className='word';
            const label=document.createElement('span');label.textContent=w.text;row.append(label);
            for(const k of ['start','end']) {
                const input=document.createElement('input');input.type='number';input.step='.01';input.value=w[k].toFixed(2);
                input.setAttribute('aria-label',`${w.text}: ${k==='start'?T('Start'):T('End')}`);input.disabled=busy;
                input.onchange=()=>timingEdit(()=>{c.words[i][k]=Number(input.value);c.karaoke={state:'edited',note:'Word timings edited — check while listening'};});
                row.append(input);
            }
            $('words').append(row);
        });
    }
    /** The beats of the project's song, from the app. They stay as they were until the ones for a change of the sound are there. */
    let songBeats={project:'',source:'',times:[]}, beatsComing=null;
    function loadBeats() {
        const pid=project?.id, source=project?.studio&&project.state==='ready'?sourceKey():'';
        if(!source||songBeats.project===pid&&songBeats.source===source) return beatsComing;
        songBeats={project:pid,source,times:songBeats.project===pid?songBeats.times:[]};
        const asked=songBeats;
        return beatsComing=api(`/api/captions/${pid}/beats`).then(times=>{
            if(songBeats===asked) {asked.times=times;drawTimeline();}
        }).catch(()=>{if(songBeats===asked) songBeats={project:'',source:'',times:[]};});  // asked again with the next change
    }
    /** Added music that is heard gives the beat, as in `beats` of captions_live.py. */
    const musicGivesBeats=()=>Boolean(project.studio?.assets?.music)&&Number(project.studio.settings.music_volume)>0;
    const steadyBeats=()=>songBeats.project===project?.id?songBeats.times:[];
    /** Where a dragged time rests: on the beats, or on loud moments in a sound without a steady beat. */
    const beatTimes=()=>steadyBeats().length?steadyBeats():CaptionTiming.detectBeats(project.peaks, project.duration);
    /** A dragged time comes to rest on a beat, the red line or a quarter second when it is near one, and first of all
        on one of `moments`. A drag that moves the red line itself passes where the line was when the drag began. */
    function snapTime(val, minBound, maxBound, playhead=video.currentTime, moments=[]) {
        if(!$('snapTimeline')?.checked) return Math.max(minBound, Math.min(maxBound, val));
        const beats=beatTimes();
        const targets=[...moments, 0, project.duration, playhead, ...beats, Math.round(val*4)/4];
        for(const t of targets) {
            if(t>=minBound && t<=maxBound && Math.abs(val-t)<0.08) return t;
        }
        return Math.max(minBound, Math.min(maxBound, val));
    }
    function drawTimeline() {
        if(!project?.duration || dragging) return;
        const timeline=$('timeline');const base=Math.max(400,$('timelineScroll').clientWidth);
        // Browsers stop drawing canvases wider than about 32,000 pixels.
        const width=Math.min(30000,base*(Number($('zoom').value)||1));
        timeline.style.width=width+'px';
        const ruler=$('timelineRuler');
        if(ruler){
            ruler.width=width;ruler.height=22;
            const rctx=ruler.getContext('2d');
            rctx.clearRect?.(0,0,width,22);
            const pxPerSec=width/Math.max(0.1,project.duration);
            const steps=[0.5,1,2,5,10,15,30,60,120];
            const majorStep=steps.find(s=>s*pxPerSec>=64)||120;
            const minorStep=majorStep/5;
            if(rctx.font!==undefined) rctx.font='11px "Segoe UI",system-ui,sans-serif';
            for(let t=0;t<=project.duration+0.0001;t+=minorStep){
                const px=Math.round(t/project.duration*width);
                const ratio=t/majorStep;
                const isMajor=Math.abs(ratio-Math.round(ratio))<0.01;
                rctx.fillStyle=isMajor?'rgba(255,255,255,0.6)':'rgba(255,255,255,0.2)';
                rctx.fillRect(px,isMajor?9:15,1,isMajor?13:7);
                if(isMajor && rctx.fillText){
                    rctx.fillStyle='#b4b6bc';
                    rctx.fillText(majorStep<1?fmt(t+.001):shortTime(t+.001),Math.min(width-42,px+4),10);
                }
            }
        }
        drawVideoLanes();
        layerEditor.drawRows();
        drawAudioTrackLane(width);
        drawWaveform(width);
        soundTools?.draw();
        drawCaptionLanes(width);
        placePlayhead();
        // An empty line of the timeline says what goes there.
        document.body?.classList.toggle('has-layers',(project.layers||[]).some(layer=>layer.kind!=='audio'));
        document.body?.classList.toggle('has-music',!$('audioTrackLane').hidden||(project.layers||[]).some(layer=>layer.kind==='audio'));
        document.body?.classList.toggle('has-translation',project.cues.some(cue=>{const state=CaptionTiming.translationState(cue,project.style?.translation_language||'en');return state.hasText&&!state.duplicate;}));
        toolbar.draw();
    }
    function laneBlock(className,start,duration,text,pane,onOpen) {
        const block=document.createElement('button');block.type='button';block.className=className+(activePane===pane?' selected':'');
        block.style.left=(Math.max(0,start)/project.duration*100)+'%';
        block.style.width=(Math.min(project.duration-start,duration)/project.duration*100)+'%';
        block.textContent=text;block.title=text;
        block.onclick=()=>{onOpen?.();switchDock(pane);drawTimeline();};
        return block;
    }
    const MOST_BLOCKS=600;  // as many cuts as the app makes of clips that repeat
    /** Clips as they will play, including changes that are not in the rendered video yet. */
    function plannedClips() {
        if(clipSequence.some(isLinked)) {
            let at=0;
            return clipSequence.map((c,index)=>{const clip={index,start:at,duration:Number(c.duration)||0,name:c.name||T('Clip {number}',{number:index+1})};at+=clip.duration;return clip;});
        }
        const {total,origin,cut}=plannedTime(),fixed=clipSequence.reduce((n,c)=>n+Math.max(0,Number(c.duration)||0),0);
        const autos=clipSequence.filter(c=>!(Number(c.duration)>0)).length;
        const auto=autos?Math.max(.2,total>fixed?(total-fixed)/autos:total/clipSequence.length):0;
        const plan=[];let t=0;
        do {
            for(const [index,c] of clipSequence.entries()) {
                if(t>=total-.05||plan.length>=MOST_BLOCKS) break;
                const duration=Math.min(Number(c.duration)>0?Number(c.duration):auto,total-t);
                plan.push({index,start:t,duration,name:c.name||T('Clip {number}',{number:index+1})});t+=duration;
            }
        } while($('comp_loop')?.checked&&!autos&&clipSequence.length&&t<total-.05&&plan.length<MOST_BLOCKS);
        // When clips neither repeat nor leave the rest open, the last one goes on to the end.
        if(plan.length&&t<total-.05&&!$('comp_loop').checked&&!leavesOpen())plan[plan.length-1].duration+=total-t;
        if(cut&&plan.length)plan[plan.length-1].duration-=cut;
        return plan.map(clip=>({...clip,start:clip.start+origin}));
    }
    /**
     * How long the video will be with a change that the app has not answered yet, and where it will begin on the timeline as it is
     * now: when the main sound starts later, its captions and layers still stand at their old times until then. `cut` is what
     * the app took off the end, because the last clip would have stood still there; it is worked out anew when a clip changes.
     */
    function plannedTime() {
        const saved=project.studio?.settings;
        if(!saved||compFilledSource===null) return {total:project.duration,origin:0,cut:0};
        if(clipSequence.some(isLinked)) return {total:clipSequence.reduce((sum,clip)=>sum+(Number(clip.duration)||0),0),origin:0,cut:0};
        const now=Object.fromEntries(['start','end','offset'].map(key=>[key,compositionValue(key)]));
        const change=(now.end-now.start+now.offset)-(saved.end-saved.start+saved.offset),origin=(now.start-now.offset)-(saved.start-saved.offset);
        const taken=Number(project.studio.cut)||0,same=Math.abs(change)<.001;
        return {total:Math.max(.1,project.duration+taken+(same?0:change)),origin:Math.abs(origin)<.001?0:Math.max(0,origin),cut:same&&!sequenceHasChanges()?taken:0};
    }
    /** Whether the time after the last clip stays open, as when clips are put on a song one by one. */
    const leavesOpen=()=>!$('comp_loop').checked&&$('comp_rest').value==='color';
    const ownsMainSound=item=>{
        const assets=project.studio?.assets||{},asset=assets[item.asset];
        return Boolean(asset?.file&&asset.file===assets.audio?.file&&!$('compAudio').files?.length);
    };
    /** Whether a clip takes its sound with it: a clip of your own video, from its first cut on. */
    const isLinked=item=>Boolean(item.linked)&&ownsMainSound(item);
    /** The clips as they are when a clip is about to be changed: from then on your own video takes its sound, captions and layers with it. */
    function cutClips() {
        const linked=project.studio?.as_linked;
        if(!linked||sequenceHasChanges()) return clipSequence;
        return linked.map((clip,index)=>({...clip,name:linked.length===clipSequence.length?clipSequence[index].name:clip.name||project.name}));
    }
    const isPictureClip=item=>item.make?.kind==='freeze'||project.studio?.assets?.[item.asset]?.kind==='image'||/\.(png|jpe?g|webp)$/i.test(item.path||item.file?.name||'');
    const plannedEnd=()=>{const {total,origin,cut}=plannedTime();return origin+total-cut;};
    /** What trimming a clip needs to know (`trimClip`). */
    const trimState=()=>({clips:cutClips(),plan:plannedClips(),total:plannedEnd(),rest:$('comp_rest').value,
        lengths:clipSequence.map(item=>Number(item.length||project.studio?.assets?.[item.asset]?.length||(ownsMainSound(item)&&project.studio.assets.audio.duration))||0),
        start:compositionValue('start'),end:compositionValue('end')-plannedTime().cut,
        soundLength:Number(project.studio?.assets?.audio?.duration)||compositionValue('end'),loop:Boolean($('comp_loop').checked),
        kinds:clipSequence.map(item=>isPictureClip(item)?'image':'video'),owns:clipSequence.map(ownsMainSound)});
    /** Take over trimmed clips, and the part of the main sound that goes with them, as one step for undo. */
    function applyTrim({clips,start,end,loop,rest},state) {
        rememberVideo();
        if(end===state?.end) end=compositionValue('end');  // the end was not dragged
        clipSequence=clips;
        $('comp_start').value=String(start);$('comp_end').value=String(end);$('comp_loop').checked=loop;$('comp_rest').value=rest;
        storeDraft('composition',{source:sourceKey(),settings:compositionSettings()});
        clipsChanged();
    }
    /** Whether a song plays over a plain colour, with no picture behind its words yet. */
    const plainBehind=()=>Boolean(project?.studio)&&!clipSequence.length&&!project.studio.assets.background&&$('comp_rest').value!=='color';
    /** Put a picture or video behind the words, for the whole song. */
    function putBehind(source) {
        if(source.file) {
            const held=new DataTransfer();held.items.add(source.file);
            $('compBackground').files=held.files;$('compBackground').dispatchEvent(new Event('change'));
        } else chooseHeld('compLibrary',{full_path:source.path,name:source.path.split(/[\\/]/).pop()});
        sayAfter=T('It is behind the words now, for the whole song. The next one you add lies on top.');
    }
    function drawVideoLanes() {
        const lane=$('videoTrackLane');
        const pending=sequenceHasChanges()&&!applying,assets=project.studio?.assets||{},cs=project.studio?.settings||{};
        const colourOnly=!clipSequence.length&&$('comp_rest').value!=='color';
        const clips=clipSequence.length?plannedClips():colourOnly?[{index:0,start:0,duration:project.duration,name:assets.background?.file==='original.mp4'?project.name:plainBehind()?T('Plain colour. Press here to choose a picture.'):T('Plain colour')}]:[];
        const blocks=clips.map(clip=>{
            const block=laneBlock('trackBlock'+(pending?' waiting':''),clip.start,clip.duration,clip.name,'video',()=>{selectedClip=clip.index;renderSequenceBox($('sequenceList'));video.currentTime=Math.min(project.duration,clip.start+.01);});
            block.classList?.toggle('selected',activePane==='video'&&clip.index===selectedClip);
            dressClip(block,clip,assets);
            if(clipSequence.length) addClipEdges(block,clip,clips);
            if(clipSequence.length>1&&clips.length===clipSequence.length) block.onpointerdown=e=>dragClip(e,block,clip,clips);
            return block;
        });
        // Time that no clip fills yet is a place to put the next one.
        const from=clips.length?clips[clips.length-1].start+clips[clips.length-1].duration:0,until=Math.min(project.duration,plannedEnd());
        if(!colourOnly&&until-from>.05) blocks.push(laneBlock('trackBlock gap',from,until-from,T('+ Add a clip or picture'),'stock'));
        if(clips.length) {
            const plus=document.createElement('button');plus.type='button';plus.className='addClip';plus.textContent='+';plus.title=T('Add a clip');plus.setAttribute('aria-label',plus.title);
            plus.onclick=()=>switchDock('stock');blocks.push(plus);
        }
        lane.replaceChildren(...blocks);
        $('keepSound').hidden=activePane!=='video'||busy||assets.audio?.has_audio===false||!clipSequence.some(ownsMainSound);
    }
    /** Small pictures of what a clip shows, on its block. A file that is still on its way in has none yet. */
    function dressClip(block,clip,assets) {
        const item=clipSequence[clip.index],key=item?item.asset:'background',asset=assets[key];
        if(!asset||item?.file||item?.path||item?.make) return;
        toolbar.dress(block,project.id,key,asset,{from:Number(item?.source_start)||0,speed:Number(item?.speed)||1,duration:clip.duration},clip.duration/project.duration*$('timeline').clientWidth);
    }
    /** Trim one clip by a number of seconds, as if its end was dragged that far. */
    function trimTo(index,side,delta) {
        const state=trimState(),at=state.plan.findIndex(block=>block.index===index);
        if(at<0||busy) return;
        applyTrim(CaptionTiming.trimClip({...state,at,side,delta}),state);
    }
    /** Delete the selected clip. Your own video's last clip leaves its sound behind, so that other clips can be put on it. */
    function deleteClip() {
        const index=Math.min(selectedClip,clipSequence.length-1),item=clipSequence[index];
        if(!item||busy) return;
        if(ownsMainSound(item)&&clipSequence.filter(ownsMainSound).length===1) {keepOnlySound();return;}
        if(clipSequence.length<2) {
            applyTrim({clips:[],start:compositionValue('start'),end:compositionValue('end'),loop:false,rest:'color'});switchDock('stock');drawTimeline();return;
        }
        const linked=cutClips().some(isLinked);
        changeClips(clips=>{clips.splice(index,1);selectedClip=Math.max(0,index-1);});
        say(linked?T('Clip deleted, with its sound and captions. Undo brings it back.'):T('Clip deleted.'));
    }
    /** Take the picture of your own video away and leave its sound where it is, so that other clips can be put on it. */
    function keepOnlySound() {
        if(!project||busy||!clipSequence.some(ownsMainSound)) return;
        applyTrim({clips:clipSequence.filter(item=>!ownsMainSound(item)),start:compositionValue('start'),end:compositionValue('end'),loop:false,rest:'color'});
        selectedClip=0;switchDock('stock');drawTimeline();
        say(T('Only the sound is left. Add clips and pictures; the song keeps its full length.'));
    }
    $('keepSound').onclick=keepOnlySound;
    /** Drag a main clip past the others to change their order. */
    function dragClip(e,block,clip,plan) {
        if(busy||e.button) return;
        const width=$('timeline').clientWidth,from=e.clientX;let to=null;
        // From the press on, so that a fast mouse cannot leave the block before the drag has begun.
        try {block.setPointerCapture?.(e.pointerId);} catch {return;}
        block.onpointermove=ev=>{
            const x=ev.clientX-from;
            if(to===null) {
                if(Math.abs(x)<4) return;
                dragging=true;video.pause();block.classList.add('moving');
            }
            block.style.transform=`translateX(${x}px)`;
            const middle=clip.start+clip.duration/2+x/width*project.duration;
            to=plan.filter(other=>other!==clip&&other.start+other.duration/2<middle).length;
        };
        const finish=cancelled=>{
            block.onpointermove=block.onpointerup=block.onpointercancel=null;
            if(to===null) return;  // it was a click
            dragging=false;block.onclick=null;
            // The click that ends the drag comes first, and must find the block it began on.
            setTimeout(()=>{
                selectedClip=clip.index;
                if(!cancelled&&to!==clip.index) {
                    changeClips(clips=>{const [moved]=clips.splice(clip.index,1);clips.splice(to,0,moved);selectedClip=to;});
                }
                switchDock('video');drawSequenceLists();
            },0);
        };
        block.onpointerup=()=>finish(false);block.onpointercancel=()=>finish(true);
    }
    /** Both ends of a main clip can be dragged. What is cut stays in the file, so dragging back out brings it back. */
    function addClipEdges(block,clip,plan) {
        const at=plan.indexOf(clip);
        for(const side of ['start','end']) {
            const edge=document.createElement('span');edge.className='edge '+(side==='start'?'left':'right');
            edge.title=`${side==='start'?T('Drag to trim the start of this clip.'):T('Drag to trim the end of this clip.')} ${T('Hold it at the edge of the window to bring back what was cut.')}`;
            edge.onclick=e=>e.stopPropagation();
            edge.onpointerdown=e=>dragClipEdge(e,block,clip,at,side);
            block.append(edge);
        }
    }
    function dragClipEdge(e,block,clip,at,side) {
        if(busy||e.button) return;
        const edge=e.currentTarget;
        e.preventDefault();e.stopPropagation();video.pause();
        try {edge.setPointerCapture?.(e.pointerId);} catch {return;}
        dragging=true;
        const state=trimState(),width=$('timeline').clientWidth,seconds=pixels=>pixels/width*project.duration,label=block.firstChild,name=block.title;
        const from=side==='start'?clip.start:clip.start+clip.duration;
        let pointer=e.clientX,pushed=0,moved=false,result=null;
        const draw=()=>{
            if(!moved&&Math.abs(pointer-e.clientX)<3) return;
            moved=true;
            const wanted=from+seconds(pointer-e.clientX)+pushed;
            // On the timeline it comes to rest on beats and on the red line; beyond its ends there is nothing to rest on.
            const place=wanted>0&&wanted<project.duration?snapTime(wanted,0,project.duration):wanted;
            result=CaptionTiming.trimClip({...state,at,side,delta:Math.round((place-from)*100)/100});
            const cutStart=side==='start'?result.moved:0,left=Math.max(0,clip.start+cutStart),long=clip.duration+(side==='start'?-1:1)*result.moved;
            block.style.left=left/project.duration*100+'%';block.style.width=Math.min(project.duration-left,long)/project.duration*100+'%';
            label.textContent=`${name} · ${long.toFixed(1)} ${T('s')}`;
            const spot=Math.max(0,Math.min(project.duration-.03,side==='start'?left:left+long-.03)),item=result.clips[clip.index];
            const asset=project.studio?.assets?.[item.asset],speed=Number(item.speed)||1,second=Number(item.source_start)||0;
            // The picture at the end that is dragged, also where it lies outside the video as it is now.
            if(video.live&&asset) video.look({kind:asset.kind,file:asset.view||asset.file,second:side==='start'?second:Math.max(0,second+long*speed-.04),frame:item.frame?CaptionFraming.at(item.frame,side==='start'?0:1):null});
            else video.currentTime=spot;
        };
        // What was cut lies outside the timeline. Held at the edge of the window, the end keeps moving outward, faster for longer videos.
        const hold=setInterval(()=>{
            const box=$('timelineScroll').getBoundingClientRect(),out=side==='start'?pointer<=box.left+4:pointer>=box.right-14;
            if(out&&moved){pushed+=(side==='start'?-1:1)*Math.max(.05,project.duration/200);draw();}
        },50);
        edge.onpointermove=ev=>{pointer=ev.clientX;draw();};
        const finish=cancelled=>{
            clearInterval(hold);
            edge.onpointermove=edge.onpointerup=edge.onpointercancel=edge.onlostpointercapture=null;dragging=false;
            selectedClip=clip.index;switchDock('video');video.look(null);
            if(!cancelled&&result&&Math.abs(result.moved)>.005) {
                applyTrim(result,state);
                const block=plannedClips()[at];
                if(block) video.currentTime=side==='start'?block.start:Math.max(block.start,block.start+block.duration-.04);
                say(state.owns[clip.index]&&!clipSequence[clip.index].linked&&result.start===state.start&&result.end===state.end&&clipSequence.length>1
                    ?T('Clip trimmed. The video’s own sound goes on underneath, and the captions stay on it.'):T('Clip trimmed.'));
            } else drawSequenceLists();
        };
        edge.onpointerup=()=>finish(false);edge.onpointercancel=edge.onlostpointercapture=()=>finish(true);
    }
    function drawAudioTrackLane(width) {
        const lane=$('audioTrackLane'),wave=$('soundLane'),main=activePane==='audio'&&soundPicked==='main';
        wave.classList.toggle('selected',main);wave.setAttribute('aria-pressed',String(main));
        if(!lane||!project) return;
        lane.replaceChildren();
        const studio=project.studio;
        if(!studio) return;
        const cs=studio.settings||{};
        const assets=studio.assets||{};
        const dur=Math.max(0.1,Number(project.duration)||1);
        const musicPendingFile=$('musicFile')?.files?.[0];
        const musicLibPath=$('musicLibrary')?.value||'';
        const savedMusic=assets.music;
        const hasMusic=Boolean(musicPendingFile||musicLibPath||(savedMusic&&!clearMusicPending));
        if(hasMusic) {
            const mb=document.createElement('div');
            mb.className='audioBlock'+(activePane==='audio'&&soundPicked==='music'?' selected':'');
            const off=Math.max(0,Number($('comp_music_offset')?.value??cs.music_offset??0)||0);
            const rawDur=Number($('comp_music_duration')?.value??cs.music_duration??0)||0;
            const spanDur=rawDur>0?Math.min(dur-off,rawDur):Math.max(0.25,dur-off);
            const mVol=Math.round(Number($('comp_music_volume')?.value??cs.music_volume??0.35)*100);
            const mName=musicPendingFile?T('{name} (pending)',{name:musicPendingFile.name}):musicLibPath?T('{name} (pending)',{name:musicLibPath.split(/[\\/]/).pop()}):savedMusic.name||savedMusic.file;
            mb.style.left=(Math.min(dur,off)/dur*100)+'%';
            mb.style.width=Math.max(4,Math.min(100,(spanDur/dur*100)))+'%';
            mb.title=T('{name}, volume {percent}%. Drag to change when it starts.',{name:mName,percent:mVol});
            mb.textContent=mName;
            mb.onpointerdown=e=>{
                if(busy) return;
                e.preventDefault();e.stopPropagation();
                const startX=e.clientX, origOffset=off;
                let moved=false;
                mb.setPointerCapture?.(e.pointerId);
                mb.onpointermove=ev=>{
                    const dx=ev.clientX-startX;
                    if(Math.abs(dx)>3) moved=true;
                    const next=Math.max(0,Math.min(Math.max(0,dur-0.25),Math.round((origOffset+(dx/Math.max(1,width))*dur)*10)/10));
                    mb.style.left=(next/dur*100)+'%';
                    mb.textContent=T('{name}, starts at {seconds} s',{name:mName,seconds:next.toFixed(1)});
                    if($('comp_music_offset')) $('comp_music_offset').value=next.toFixed(1);
                };
                const finish=()=>{
                    mb.onpointermove=null;mb.onpointerup=null;mb.onpointercancel=null;
                    if(!moved) {showPane('audio','music');toolbar.pick('music');drawTimeline();}
                    else if($('comp_music_offset')) $('comp_music_offset').dispatchEvent(new Event('change'));
                };
                mb.onpointerup=finish;
                mb.onpointercancel=finish;
            };
            lane.append(mb);
            if(musicGivesBeats()) {
                // Under the pointer the block itself stays, so that the music can still be dragged.
                const marks=document.createElement('canvas');marks.className='beatMarks';marks.width=width;marks.height=26;
                drawBeats(marks.getContext('2d'),width,26);lane.append(marks);
            }
        }
        lane.hidden=!hasMusic;$('musicLabel').hidden=!hasMusic;
    }
    function drawWaveform(width) {
        const canvas=$('waveform'),height=36;canvas.width=width;canvas.height=height;
        const ctx=canvas.getContext('2d');ctx.fillStyle='#8f97b8';
        const peaks=project.peaks||[], max=Math.max(.01,...peaks);
        peaks.forEach((p,i)=>{const h=Math.max(1,p/max*(height-8));ctx.fillRect(i/peaks.length*width,(height-h)/2,Math.max(1,width/peaks.length),h);});
        if(!musicGivesBeats()) drawBeats(ctx,width,height);
    }
    /** A thin mark on every beat, and a longer one on every fourth. Marks that would stand too close together are left out. */
    function drawBeats(ctx,width,height) {
        const beats=steadyBeats();
        if(beats.length<2||!$('snapTimeline').checked) return;
        const apart=(beats[beats.length-1]-beats[0])/(beats.length-1)/project.duration*width;
        beats.forEach((beat,i)=>{
            const strong=i%4===0;
            if((strong?apart*4:apart)<7) return;
            ctx.fillStyle=strong?'rgba(255,255,255,.75)':'rgba(255,255,255,.45)';
            ctx.fillRect(Math.round(beat/project.duration*width),0,1,strong?height:8);
        });
    }
    function drawCaptionLanes(width) {
        const lang=project.style?.translation_language||'en';
        const translations=[],sung=[],twins=new Map(),romanized=Boolean(project.style?.romanize)&&project.cues.some(romanLine);
        document.body?.classList.toggle('has-roman',romanized);
        $('blocks').replaceChildren();
        project.cues.forEach((c,i)=>{
            const block=document.createElement('div');block.className='block'+(selected===i?' selected':'');block.textContent=c.text;block.title=c.text;
            block.style.left=c.start/project.duration*100+'%';block.style.width=(c.end-c.start)/project.duration*100+'%';
            for(const side of ['left','right']) {const edge=document.createElement('span');edge.className='edge '+side;block.append(edge);}
            block.onpointerdown=e=>{
                if(busy)return;
                e.preventDefault();video.pause();selected=i;switchDock('style');fillSelection();drawList();
                document.querySelectorAll('.block.selected,.trBlock.selected,.romBlock.selected').forEach(n=>n.classList.remove('selected'));block.classList.add('selected');for(const twin of twins.get(i)||[]) twin.classList.add('selected');
                const original=copy(c), x=e.clientX, side=e.target.classList.contains('left')?'start':e.target.classList.contains('right')?'end':'move';
                checkpoint();dragging=true;let moved=false;block.setPointerCapture(e.pointerId);
                const before=i?project.cues[i-1].end:0, after=i+1<project.cues.length?project.cues[i+1].start:project.duration;
                block.onpointermove=ev=>{
                    if(!moved&&Math.abs(ev.clientX-x)<3)return;
                    const delta=(ev.clientX-x)/width*project.duration;
                    if(side==='move') {
                        const rawStart=snapTime(original.start+delta, before, after-(original.end-original.start));
                        const shift=rawStart-original.start;
                        c.start=original.start+shift;c.end=original.end+shift;
                        c.words=original.words.map(w=>({...w,start:Math.max(c.start,Math.min(c.end,w.start+shift)),end:Math.max(c.start,Math.min(c.end,w.end+shift))}));
                        if(c.words.length){c.words[0].start=c.start;c.words[c.words.length-1].end=c.end;}
                    } else {
                        c[side]=side==='start'?snapTime(original.start+delta,before,original.end-.05):snapTime(original.end+delta,original.start+.05,after);
                        c.words=[];
                    }
                    block.style.left=c.start/project.duration*100+'%';block.style.width=(c.end-c.start)/project.duration*100+'%';
                    moved=true;for(const twin of twins.get(i)||[]) Object.assign(twin.style,{left:block.style.left,width:block.style.width});
                    video.currentTime=side==='end'?Math.max(c.start,c.end-.02):c.start;drawCaption();
                };
                const end=()=>{dragging=false;block.onpointermove=null;block.onpointerup=null;block.onpointercancel=null;
                    if(moved)changed();else{history.pop();select(i);}};
                block.onpointerup=end;block.onpointercancel=end;
            };
            const state=CaptionTiming.translationState(c,lang,project.style),need=needOf(c);
            const twin=document.createElement('button');twin.type='button';twin.className='trBlock'+(selected===i?' selected':'')+(state.hasText&&!state.duplicate?'':' empty')+(['missing','old','unsure'].includes(need)?' pending':'');
            twin.textContent=state.duplicate?T('Same as the original'):state.hasText?state.entry.text:need==='missing'?NEEDS.missing[0]:'';
            twin.title=[['missing','old','unsure'].includes(need)&&NEEDS[need][0],state.hasText?state.entry.text:!need&&T('No translation yet')].filter(Boolean).join(': ');
            twin.style.left=block.style.left;twin.style.width=block.style.width;
            // One press opens the style of this row, two open its words.
            twin.onclick=()=>{select(i);openRow('translation');};
            twin.ondblclick=()=>{select(i);toolbar.open('captions');focusEnd('sideTranslationText');};
            twins.set(i,[twin]);translations.push(twin);
            if(romanized&&romanLine(c)) {
                const roman=document.createElement('button');roman.type='button';roman.className='romBlock'+(selected===i?' selected':'');roman.textContent=roman.title=romanLine(c);
                Object.assign(roman.style,{left:block.style.left,width:block.style.width});
                roman.onclick=()=>{select(i);openRow('romanized');};
                roman.ondblclick=()=>{select(i);toolbar.open('captions');focusEnd('romanText');};
                twins.get(i).push(roman);sung.push(roman);
            }
            $('blocks').append(block);
        });
        $('trBlocks').replaceChildren(...translations);$('romBlocks').replaceChildren(...sung);
    }
    function placePlayhead() {
        const phPct=video.currentTime/Math.max(0.01,project.duration)*100;
        $('playhead').style.left=phPct+'%';
        if($('playheadBadge')){
            $('playheadBadge').textContent=fmt(video.currentTime);
            $('playheadBadge').style.left=phPct<4?'2px':'50%';
            $('playheadBadge').style.transform=phPct<4?'none':phPct>96?'translateX(-100%)':'translateX(-50%)';
        }
    }
    function drawDownloads() {
        $('downloads').replaceChildren();
        (project?.exports||[]).slice().reverse().forEach((name,i)=>{
            const link=document.createElement('a');link.href=media(name)+'?download=1';
            link.textContent=name.startsWith('check_')?T('5-second try-out {number}',{number:project.exports.length-i}):T('Video {number}',{number:project.exports.length-i});
            $('downloads').append(link);
        });
        $('pastExports').hidden=!project?.exports?.length;
        const saved=project?.last_export_path||'';
        $('exportFolder').hidden=!saved;$('exportPath').textContent=saved?T('Saved to {place}',{place:saved}):'';
    }
    $('openExported').onclick=$('openExportFolder').onclick=act(()=>api('/api/open_folder','POST',{path:project.last_export_path}));
    async function create(form) {
        await save();clearTimeout(uploadDraftTimer);await saveUploadDraft();
        video.pause();setBusy(true);say(T('Copying video and preparing your project…'));
        try {
            const created=await api('/api/captions','POST',form);
            clearUploadInputs();project=created;dirty=false;history=[];future=[];undoPresses.clear();selected=-1;
            video.removeAttribute?.('src');$('empty').hidden=false;$('empty').style.display='';
            $('getCaptions').hidden=false;toolbar.home();layout.panel(true);
            refresh();poll();
        }
        catch(e){setBusy(false);throw e;}
    }
    const selectedStock={song:null,composition:null};
    let toolbar=null,colourPanel=null,soundTools=null,sayAfter='',translateNext='',translateRest=false,oneStep=false,listened=false;
    let activePane='style',soundPicked='add',songAdded=false,selectedClip=0,savedComposition='';
    let clipSequence=[];
    let appliedSequence='[]';
    /** Names the video as the app last put it together; drafts of changes belong to one of these. */
    const sourceKey=()=>project.arrangement||project.source;
    let applying=false,againSoon=false,firstChange=true,sending=null,pressing=false;
    for(const [type,down] of [['pointerdown',true],['pointerup',false],['pointercancel',false]]) window.addEventListener(type,()=>{pressing=down;},true);
    const sequenceHasChanges=()=>JSON.stringify(clipSequence)!==appliedSequence;
    let clipSequenceSource=null;
    /** A clip's own volume, speaker switch, matched colours and framing, only where they were changed, as the app saves them. */
    const clipSound=item=>({...(item.volume!==undefined&&item.volume!==1?{volume:Number(item.volume)||0}:{}),...(item.muted?{muted:true}:{}),...(item.match?{match:item.match}:{}),...(item.better?{better:item.better}:{}),...(item.frame?{frame:item.frame}:{})});
    function syncSequenceFromProject(force=false) {
        if(!project?.studio){clipSequence=[];appliedSequence='[]';clipSequenceSource=null;return;}
        const sig=`${project.id}:${sourceKey()}`;
        if(!force && clipSequenceSource===sig) return;
        clipSequenceSource=sig;
        const savedSeq=project.studio.settings?.sequence||[];
        if(savedSeq.length) {
            clipSequence=savedSeq.map(item=>({
                asset:item.asset,
                name:item.name||project.studio.assets?.[item.asset]?.name||project.studio.assets?.[item.asset]?.file||item.asset,
                duration:Number(item.duration)||0,
                speed:Number(item.speed)||1,
                source_start:Number(item.source_start)||0,
                ...clipSound(item),...(item.linked?{linked:true}:{})
            }));
        } else if(project.studio.assets?.background) {
            const bg=project.studio.assets.background;
            clipSequence=[{
                asset:'background',
                name:bg.name||bg.provenance?.attribution||(bg.file==='original.mp4'?project.name:bg.file)||T('Current video'),
                duration:0,
                speed:Number(project.studio.settings?.background_speed)||1,
                source_start:Number(project.studio.settings?.background_start)||0
            }];
        } else {
            clipSequence=[];
        }
        appliedSequence=JSON.stringify(clipSequence);
        const draft=readDraft('sequence');
        // An empty draft never replaces real clips: older versions saved one while a new video was still being prepared.
        if(!force && draft?.source===sourceKey() && draft.clips?.length)clipSequence=draft.clips;
    }
    /** Remember the video as it is, for undo, before something about it is changed. */
    function rememberVideo() { if(project?.studio&&!applying){say('');pushUndo({kind:'video',state:undoKinds.video.read()});} }
    /** Change the clips as one step for undo, and put the change in the video. */
    function changeClips(change) {
        rememberVideo();clipSequence=cutClips();
        if(clipSequence.some(isLinked))$('comp_loop').checked=false;
        change(clipSequence);clipsChanged();
    }
    function clipsChanged() {drawSequenceLists();applySoon();}
    /** A clip's speaker button and volume, or nothing for a picture and for the clip whose sound is the main sound already. */
    function clipSoundRow(item) {
        const assets=project?.studio?.assets||{},asset=assets[item.asset];
        if(asset?.kind==='image'||/\.(png|jpe?g|webp)$/i.test(item.path||item.file?.name||'')||(asset&&asset.file===assets.audio?.file)) return [];
        // The volume that all clips share starts at zero, so a clip is heard when that one is up and the clip itself is not muted.
        const shared=$('comp_background_volume'),on=Number(shared.value)>0&&!item.muted;
        const row=document.createElement('div');row.className='seqControls seqLoud';
        const speaker=document.createElement('button');speaker.type='button';speaker.className='seqSound'+(on?' on':'');speaker.disabled=busy;
        speaker.textContent=on?T('Sound on'):T('Sound off');speaker.setAttribute('aria-pressed',String(on));speaker.title=on?T('Mute this clip'):T('Hear this clip');
        speaker.onclick=()=>changeClips(()=>{if(on)item.muted=true;else hearClip(item);});
        row.append(speaker);
        if(on) {
            const level=document.createElement('input');level.type='range';level.min='0';level.max='100';level.step='5';level.disabled=busy;
            level.value=String(Math.round((item.volume??1)*100));level.title=T('Volume of this clip');level.setAttribute('aria-label',T('Volume of {name}',{name:item.name}));
            const badge=document.createElement('span');badge.className='rangeVal';badge.textContent=level.value+'%';
            level.oninput=()=>{badge.textContent=level.value+'%';};
            level.onchange=()=>changeClips(()=>{if(level.value==='100')delete item.volume;else item.volume=Number(level.value)/100;});
            row.append(level,badge);
        }
        return [row];
    }
    /** Let a clip's own sound be heard. Turning up what all clips share would let every clip be heard, so the others stay silent. */
    function hearClip(item) {
        const shared=$('comp_background_volume');delete item.muted;
        if(Number(shared.value)>0) return;
        for(const other of clipSequence) if(other!==item&&!isLinked(other)&&!isPictureClip(other)) other.muted=true;
        shared.value='1';
    }
    function renderSequenceBox(container) {
        if(!container) return;
        container.replaceChildren();
        if(!clipSequence.length) {
            const hint=document.createElement('span');hint.className='hint';
            hint.textContent=T('No clips. The video shows a plain colour.');
            container.append(hint);
            return;
        }
        clipSequence.forEach((item,idx)=>{
            const pill=document.createElement('div');pill.className='seqItem'+(idx===selectedClip?' selected':'');

            // Row 1: Header (Badge, Title, Reorder Controls, Delete Button)
            const row1=document.createElement('div');row1.className='seqHeader';
            const num=document.createElement('span');num.className='seqBadge';num.textContent=String(idx+1);
            const name=document.createElement('span');name.className='seqName';name.textContent=item.name||T('Clip {number}',{number:idx+1});name.title=item.name||'';

            const actions=document.createElement('div');actions.className='seqActions';
            const leftBtn=document.createElement('button');leftBtn.type='button';leftBtn.className='seqIconBtn';leftBtn.textContent='◀';leftBtn.title=T('Move clip earlier');leftBtn.disabled=busy||idx===0;
            leftBtn.onclick=()=>changeClips(clips=>{[clips[idx-1],clips[idx]]=[clips[idx],clips[idx-1]];});
            const rightBtn=document.createElement('button');rightBtn.type='button';rightBtn.className='seqIconBtn';rightBtn.textContent='▶';rightBtn.title=T('Move clip later');rightBtn.disabled=busy||idx===clipSequence.length-1;
            rightBtn.onclick=()=>changeClips(clips=>{[clips[idx],clips[idx+1]]=[clips[idx+1],clips[idx]];});

            const delBtn=document.createElement('button');delBtn.type='button';delBtn.className='seqDelBtn';delBtn.textContent='✕';delBtn.title=T('Remove clip from sequence');delBtn.disabled=busy;
            delBtn.onclick=()=>{selectedClip=idx;deleteClip();};

            actions.append(leftBtn,rightBtn,delBtn);
            row1.append(num,name,actions);

            // Row 2: Duration & Playback Speed
            const row2=document.createElement('div');row2.className='seqControls';

            const durWrap=document.createElement('div');durWrap.className='seqField';
            const durIcon=document.createElement('span');durIcon.className='seqFieldIcon';durIcon.textContent=T('Length');
            const durInput=document.createElement('input');durInput.type='number';durInput.min='0';durInput.max='1200';durInput.step='0.5';
            const ownLength=clipSequence.some(isLinked)||(clipSequence.length===1&&Boolean(project.studio?.as_linked)),block=ownLength?plannedClips()[idx]:null;
            durInput.value=String(block?Math.round(block.duration*100)/100:item.duration||0);durInput.disabled=busy;
            durInput.title=ownLength?T('How long this clip is, in seconds'):T('How long this clip is, in seconds (0 = share the song evenly)');
            durInput.onchange=()=>{
                if(ownLength) trimTo(idx,'end',(Number(durInput.value)||0)-block.duration);
                else changeClips(()=>{item.duration=Math.max(0,Number(durInput.value)||0);});
            };
            const durUnit=document.createElement('span');durUnit.className='seqFieldUnit';durUnit.textContent=(ownLength||Number(item.duration)>0?T('s'):T('s, auto'));
            durWrap.append(durIcon,durInput,durUnit);

            const spdWrap=document.createElement('div');spdWrap.className='seqField';
            const spdIcon=document.createElement('span');spdIcon.className='seqFieldIcon';spdIcon.textContent=T('Speed');
            const spdSel=document.createElement('select');spdSel.className='seqSpeed';spdSel.title=T('Clip playback speed');spdSel.disabled=busy;
            [{l:T('0.25× Slow'),v:0.25},{l:T('0.5× Slow'),v:0.5},{l:'0.75×',v:0.75},{l:T('1× Normal'),v:1},{l:'1.25×',v:1.25},{l:'1.5×',v:1.5},{l:T('2× Fast'),v:2},{l:T('4× Hyper'),v:4}].forEach(o=>{
                const opt=new Option(o.l,String(o.v));
                if(Math.abs((Number(item.speed)||1)-o.v)<0.05) opt.selected=true;
                spdSel.add(opt);
            });
            spdSel.onchange=()=>changeClips(clips=>{
                const clip=clips[idx],speed=Number(spdSel.value)||1;
                // Where clips make the video, a faster clip shows the same part in less time.
                if(clips.some(isLinked)&&!isPictureClip(clip)) clip.duration=Math.max(.2,Math.round(clip.duration*(Number(clip.speed)||1)/speed*1000)/1000);
                clip.speed=speed;
            });
            spdWrap.append(spdIcon,spdSel);

            const source=document.createElement('input');source.type='number';source.min='0';source.max='7200';source.step='.01';
            source.value=String(item.source_start||0);source.title=T('Source start (seconds)');source.setAttribute('aria-label',T('Source start (seconds)'));source.disabled=busy;
            source.onchange=()=>{
                // Where the sound goes with the clip this is the same as dragging its start.
                if(ownLength||clipSequence.length===1&&ownsMainSound(item)) {trimTo(idx,'start',((Number(source.value)||0)-(Number(item.source_start)||0))/(Number(item.speed)||1));return;}
                changeClips(()=>{item.source_start=Math.max(0,Number(source.value)||0);});};
            const sourceRow=document.createElement('label');sourceRow.className='seqControls';sourceRow.textContent=T('Skip first (s)');source.style.width='80px';sourceRow.append(source);
            row2.append(durWrap,spdWrap);
            pill.append(row1,row2,sourceRow,...clipSoundRow(item));
            container.append(pill);
        });
    }
    function drawSequenceLists() {
        // Until the video is prepared there are no clips to keep, so an empty list is not a change.
        if(project?.studio) {
            if(!clipSequence.some(c=>c.file))storeDraft('sequence',sequenceHasChanges()?{source:sourceKey(),clips:clipSequence}:null);
        }
        scheduleUploadDraft();
        renderSequenceBox($('sequenceList'));
        syncApplyBar();
        drawTimeline();
    }
    let uploadDraftTimer=null,restoringUploads=false,clearMusicPending=false;
    let liveMusicBlobUrl=null,liveMusicBlobFile=null,liveMusicSourceKey='',auditioningMusic=false;
    const uploadInputIds=['compAudio','compBackground','musicFile'];
    function liveMusicCfg(){
        return {
            // Played beside the clips each sound has its own volume; beside a finished file the louder one sets the measure.
            separate: video.live,
            mainVol: Number($('comp_volume')?.value ?? 1),
            musicVol: Number($('comp_music_volume')?.value ?? 0.35),
            start: Number($('comp_music_start')?.value ?? 0),
            offset: Number($('comp_music_offset')?.value ?? 0),
            duration: Number($('comp_music_duration')?.value ?? 0),
            fadeIn: Number($('comp_music_fade_in')?.value ?? 0),
            fadeOut: Number($('comp_music_fade_out')?.value ?? 0),
            loop: Boolean($('comp_music_loop')?.checked ?? true),
            ducking: Boolean($('comp_music_ducking')?.checked ?? true),
        };
    }
    function resolveLiveMusicSource(){
        if(clearMusicPending) return null;
        const pendingFile=$('musicFile')?.files?.[0];
        if(pendingFile){
            if(liveMusicBlobFile!==pendingFile){
                if(liveMusicBlobUrl && typeof URL!=='undefined' && URL.revokeObjectURL) URL.revokeObjectURL(liveMusicBlobUrl);
                liveMusicBlobFile=pendingFile;
                liveMusicBlobUrl=(typeof URL!=='undefined' && URL.createObjectURL) ? URL.createObjectURL(pendingFile) : '';
            }
            return {kind:'pending-file',url:liveMusicBlobUrl,label:pendingFile.name};
        }
        const pendingLib=$('musicLibrary')?.value||'';
        if(pendingLib){
            return {kind:'pending-lib',url:`/api/preview_file?path=${encodeURIComponent(pendingLib)}`,label:pendingLib.split(/[\\/]/).pop()};
        }
        const music=project?.studio?.assets?.music;
        if(music?.file){
            return {kind:'baked',url:media(musicFileWithEffects||music.view||music.file),label:music.name||music.file};
        }
        return null;
    }
    function stopAuditionMusic(){
        const audioEl=$('liveMusicAudio');
        if(auditioningMusic){
            auditioningMusic=false;
            audioEl?.pause?.();
        }
        if($('auditionMusicBtn')) $('auditionMusicBtn').textContent=T('Play song');
    }
    function isStageLiveMixEnabled(src){
        // In a finished file the music is part of the sound already; everywhere else it plays beside the video.
        return Boolean(project && src && !auditioningMusic && (video.live || src.kind!=='baked' && !project?.studio?.assets?.music));
    }
    function syncLiveMusicAudioSource(src){
        const audioEl=$('liveMusicAudio');
        if(!audioEl) return;
        const nextUrl=src?.url||'';
        const nextKey=src?`${src.kind}:${nextUrl}`:'';
        if(liveMusicSourceKey!==nextKey){
            liveMusicSourceKey=nextKey;
            stopAuditionMusic();
            if(nextUrl){
                if(audioEl.getAttribute?.('src')!==nextUrl) audioEl.src=nextUrl;
            } else {
                audioEl.pause?.();
                audioEl.removeAttribute?.('src');
                liveMusicBlobFile=null;
                if(liveMusicBlobUrl && typeof URL!=='undefined' && URL.revokeObjectURL){
                    URL.revokeObjectURL(liveMusicBlobUrl);
                    liveMusicBlobUrl=null;
                }
            }
        }
        if($('auditionMusicBtn')) $('auditionMusicBtn').disabled=busy||!src;
    }
    let room=1,roomAt=0;
    /** How far the music steps back under the main sound at the red line. Like the export it steps back at once and returns slowly. */
    function musicMakesRoom(){
        if(!$('comp_music_ducking')?.checked||project.studio?.assets?.audio?.has_audio===false||!(Number($('comp_volume').value)>0)) return 1;
        const peaks=project.peaks||[],around=Math.round(video.currentTime/project.duration*peaks.length),level=Math.max(0,...peaks.slice(Math.max(0,around-1),around+2));
        const wanted=CaptionPlayer.musicUnder(level),moment=clockNow(),passed=Math.min(1,(moment-roomAt)/1000);
        roomAt=moment;room=wanted<room?wanted:Math.min(wanted,room+(wanted-room)*(1-Math.exp(-passed/.32))+.001);
        return room;
    }
    function syncLiveMusicToVideo(forceSeek=false){
        const audioEl=$('liveMusicAudio'), badge=$('liveMusicPreviewBadge');
        const src=resolveLiveMusicSource();
        syncLiveMusicAudioSource(src);
        if(auditioningMusic){
            if(badge){badge.textContent=T('Playing the song');badge.classList.toggle('is-active',true);badge.classList.toggle('is-baked',false);}
            return;
        }
        if(!isStageLiveMixEnabled(src)){
            audioEl?.pause?.();
            try{video.volume=1;}catch(_){}
            if(badge){
                if(src?.kind==='baked' || (src && project?.studio?.assets?.music)){
                    badge.textContent='Baked in video · ▶ Audition / Apply';
                    badge.classList.toggle('is-baked',true);
                    badge.classList.toggle('is-active',false);
                } else {
                    badge.textContent='Standby';
                    badge.classList.toggle('is-baked',false);
                    badge.classList.toggle('is-active',false);
                }
            }
            return;
        }
        const state=CaptionTiming.computeLiveMusicState(video.currentTime||0, audioEl?.duration, liveMusicCfg(), project?.cues||[]);
        if(video.live) state.musicVolume*=musicMakesRoom();
        try{video.volume=state.videoVolume;}catch(_){}
        if(!audioEl || !state.active || video.paused){
            audioEl?.pause?.();
            if(badge){
                badge.textContent=state.active?'● Live Ready':'● Wait for offset';
                badge.classList.toggle('is-active',false);
                badge.classList.toggle('is-baked',false);
            }
            return;
        }
        try{audioEl.playbackRate=Number(video.playbackRate)||1;}catch(_){}
        try{if(video.live)video.loud(audioEl,state.musicVolume);else audioEl.volume=state.musicVolume;}catch(_){}
        const cur=Number(audioEl.currentTime)||0;
        if(forceSeek || Math.abs(cur-state.targetTime)>0.14){
            try{audioEl.currentTime=state.targetTime;}catch(_){}
        }
        if(audioEl.paused){
            const p=audioEl.play?.();
            if(p && typeof p.catch==='function') p.catch(()=>{});
        }
        if(badge){
            badge.textContent=state.ducked?'🔉 Live Mix (Ducking)':'🔊 Live Mixing';
            badge.classList.toggle('is-active',true);
            badge.classList.toggle('is-baked',false);
        }
    }
    function syncMusicMixerUi(){
        const mainVol=Math.max(0,Number($('comp_volume')?.value??1)||0);
        const musicVol=Math.max(0,Number($('comp_music_volume')?.value??0.35)||0);
        const clipVol=Math.max(0,Number($('comp_background_volume')?.value??0)||0);
        if($('mixerMainVolRange')) $('mixerMainVolRange').value=String(mainVol);
        if($('mixerMainVolVal')) $('mixerMainVolVal').textContent=`${Math.round(mainVol*100)}%`;
        if($('mixerMusicVolRange')) $('mixerMusicVolRange').value=String(musicVol);
        if($('mixerMusicVolVal')) $('mixerMusicVolVal').textContent=`${Math.round(musicVol*100)}%`;
        if($('mixerClipVolRange')) $('mixerClipVolRange').value=String(clipVol);
        if($('mixerClipVolVal')) $('mixerClipVolVal').textContent=`${Math.round(clipVol*100)}%`;
        const pendingFile=$('musicFile')?.files?.[0];
        const pendingLib=$('musicLibrary')?.value||'';
        const savedMusic=project?.studio?.assets?.music;
        const badge=$('activeMusicBadge');
        if(badge) {
            badge.textContent=pendingFile?T('{name} (not in the video yet)',{name:pendingFile.name})
                :pendingLib?T('{name} (not in the video yet)',{name:pendingLib.split(/[\\/]/).pop()})
                :clearMusicPending?T('Music will be removed')
                :savedMusic?savedMusic.name||savedMusic.file
                :T('No music added.');
        }
        if($('clearMusicBtn')) $('clearMusicBtn').hidden=!(savedMusic||pendingFile||pendingLib)||clearMusicPending;
        const activeShape=$('comp_shape')?.value||project?.studio?.settings?.shape||'portrait';
        document.querySelectorAll('[data-shape-pill]').forEach(b=>b.classList.toggle('active',b.dataset.shapePill===activeShape));
        syncLiveMusicToVideo(false);
        syncApplyBar();
    }
    function clearUploadInputs(){
        stopAuditionMusic();
        selectedStock.composition=null;clearMusicPending=false;
        if($('compStockNotice')){$('compStockNotice').hidden=true;$('compStockNotice').textContent='';}
        if($('snapFaceStatus'))$('snapFaceStatus').textContent='';
        for(const id of uploadInputIds)if($(id))$(id).value='';
        for(const id of ['compLibrary','musicLibrary'])if($(id))$(id).value='';
        $('compClear').checked=false;
        syncMusicMixerUi();
    }
    function uploadDatabase(){return new Promise((resolve,reject)=>{
        const req=indexedDB.open('creator-upload-drafts',1);
        req.onupgradeneeded=()=>req.result.createObjectStore('projects');
        req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error);
    });}
    async function saveUploadDraft(){
        if(!project||restoringUploads||typeof indexedDB==='undefined')return;
        const pid=project.id,source=sourceKey(),files={};
        for(const id of uploadInputIds)files[id]=Array.from($(id)?.files||[]);
        const sequence=clipSequence.map(c=>({...c}));
        const selections={library:$('compLibrary').value,musicLibrary:$('musicLibrary')?.value||'',
            names:Object.fromEntries(['compLibrary','musicLibrary'].map(id=>[id,$(id).selectedOptions?.[0]?.textContent||''])),
            clear:$('compClear').checked,
            clearMusicPending,stockComposition:selectedStock.composition};
        const bytes=[...Object.values(files).flat(),...sequence.map(c=>c.file).filter(Boolean)].reduce((n,f)=>n+f.size,0);
        if(bytes>512*1024*1024)throw Error(T('Upload draft exceeds 512 MB. Apply the composition before switching projects to keep these uploads.'));
        const db=await uploadDatabase();
        try{await new Promise((resolve,reject)=>{const tx=db.transaction('projects','readwrite');tx.objectStore('projects').put({source,files,sequence,selections},pid);tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error);tx.onabort=()=>reject(tx.error);});}
        finally{db.close();}
    }
    function scheduleUploadDraft(){if(restoringUploads)return;clearTimeout(uploadDraftTimer);uploadDraftTimer=setTimeout(()=>saveUploadDraft().catch(e=>say(e.message||T('Upload draft could not be stored. Keep this tab open or apply the composition before closing.'),true)),500);}
    async function restoreUploadDraft(){
        if(!project||typeof indexedDB==='undefined')return;
        restoringUploads=true;const pid=project.id;
        try{const db=await uploadDatabase();let draft;
            try{draft=await new Promise((resolve,reject)=>{const req=db.transaction('projects').objectStore('projects').get(pid);req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error);});}finally{db.close();}
            const submission=readDraft('composition-submission');
            if(project.id!==pid||!draft||(draft.source!==sourceKey()&&draft.source!==submission?.source))return;
            for(const id of uploadInputIds){const files=draft.files?.[id]||[];if($(id)){const transfer=new DataTransfer();files.forEach(f=>transfer.items.add(f));$(id).files=transfer.files;}}
            holdChoice('compLibrary',draft.selections?.library||'',draft.selections?.names?.compLibrary);
            holdChoice('musicLibrary',draft.selections?.musicLibrary||'',draft.selections?.names?.musicLibrary);
            $('compClear').checked=!!draft.selections?.clear;
            clearMusicPending=!!draft.selections?.clearMusicPending;
            selectedStock.composition=draft.selections?.stockComposition||null;
            if($('compStockNotice')&&selectedStock.composition?.provenance?.attribution){
                $('compStockNotice').hidden=false;
                $('compStockNotice').textContent=T('Added: {name}',{name:translateMessage(selectedStock.composition.provenance.attribution)});
            }
            if(draft.sequence.some(c=>c.file)){clipSequence=draft.sequence;drawSequenceLists();}
            syncMusicMixerUi();
        }catch{say(T('Could not restore uploaded draft files. Saved project media is still available.'),true);}
        finally{restoringUploads=false;}
    }
    $('compBackground')?.addEventListener('change',event=>{
        const file=$('compBackground').files[0];
        if(!file||clipSequence.length<2) return;
        event.stopImmediatePropagation();$('compBackground').value='';
        act(()=>replaceClip({file,name:file.name}))();
    });
    for(const id of ['compAudio','compBackground','compLibrary','compClear'])$(id)?.addEventListener('change',()=>{rememberVideo();scheduleUploadDraft();drawTimeline();applySoon();});
    $('musicFile')?.addEventListener('change',()=>{if($('musicFile')?.files?.length){songAdded=true;clearMusicPending=false;if($('musicLibrary'))$('musicLibrary').value='';}rememberVideo();scheduleUploadDraft();syncMusicMixerUi();drawTimeline();applySoon();});
    $('musicLibrary')?.addEventListener('change',()=>{if($('musicLibrary')?.value){songAdded=true;clearMusicPending=false;if($('musicFile'))$('musicFile').value='';}rememberVideo();scheduleUploadDraft();syncMusicMixerUi();drawTimeline();applySoon();});
    if($('auditionMusicBtn')) $('auditionMusicBtn').onclick=()=>{
        const src=resolveLiveMusicSource(), audioEl=$('liveMusicAudio');
        if(!src || !audioEl) return;
        syncLiveMusicAudioSource(src);
        if(auditioningMusic){
            stopAuditionMusic();
            syncLiveMusicToVideo(false);
            return;
        }
        video.pause();
        auditioningMusic=true;
        const cfg=liveMusicCfg();
        try{audioEl.currentTime=cfg.start;}catch(_){}
        try{audioEl.volume=Math.max(0.05,Math.min(1,cfg.musicVol));}catch(_){}
        const p=audioEl.play?.();
        if(p && typeof p.catch==='function') p.catch(()=>{});
        $('auditionMusicBtn').textContent=T('Stop song');
        syncLiveMusicToVideo(false);
    };
    if($('liveMusicAudio')){
        $('liveMusicAudio').addEventListener?.('ended',()=>{
            if(auditioningMusic){stopAuditionMusic();syncLiveMusicToVideo(false);}
        });
    }
    async function refreshLibraries() {
        const entries=await api('/api/gallery');
        const videos=entries.filter(e=>e.type==='video'&&e.folder!=='Caption Projects');
        $('downloadsSection').hidden=!videos.length;
        $('recentDownloads').replaceChildren(...videos.slice(0,8).map(e=>videoCard(e.name,e.folder||'',`/api/preview_file?path=${encodeURIComponent(e.full_path)}`,async()=>{const f=new FormData();f.append('path',e.full_path);await create(f);})));
    }
    /** Let the person pick a saved file, or go on to a file from this PC. `types` are the types that fit, `first` the one that shows first. */
    function fromLibrary({title,types,first='',input,done}){
        window.chooseSavedFile({title,types,first,other:[T('From this PC'),()=>$(input).click()],done:act(done)});
    }
    /** Put a saved file in one of the lists that hold a choice until it is taken in. */
    function holdChoice(id,path,name){
        const list=$(id);
        if(path&&![...list.options].some(option=>option.value===path))list.append(new Option(name,path));
        list.value=path;
    }
    function chooseHeld(id,file){holdChoice(id,file.full_path,file.name);$(id).dispatchEvent(new Event('change'));}
    // A new song project: the song and what is behind it each come from the Library or from this PC.
    let chosenSong=null,songBehind=null;
    function showSongChoices(){
        say('');  // "Choose your song first" is answered
        const song=$('songFile').files[0]?.name||chosenSong?.name||'',behind=$('songBackground').files[0]?.name||songBehind?.name||'';
        $('songChosen').textContent=song;$('songChosen').hidden=!song;
        $('songBackgroundChosen').textContent=behind;$('songBackgroundRow').hidden=!behind;
    }
    $('songFile').onchange=()=>{if($('songFile').files.length)chosenSong=null;showSongChoices();};
    $('songBackground').onchange=()=>{if($('songBackground').files.length)songBehind=null;showSongChoices();};
    $('songFromLibrary').onclick=()=>fromLibrary({title:T('Choose a song'),types:['audio','video'],first:'audio',input:'songFile',
        done:file=>{chosenSong={path:file.full_path,name:file.name};$('songFile').value='';showSongChoices();}});
    $('songBackgroundFromLibrary').onclick=()=>fromLibrary({title:T('Choose a picture or video'),types:['image','video'],input:'songBackground',
        done:file=>{songBehind={path:file.full_path,name:file.name};$('songBackground').value='';showSongChoices();}});
    $('songBackgroundClear').onclick=()=>{songBehind=null;$('songBackground').value='';showSongChoices();};
    $('musicFromLibrary').onclick=()=>fromLibrary({title:T('Choose a song'),types:['audio','video'],first:'audio',input:'musicFile',done:file=>chooseHeld('musicLibrary',file)});
    // With several clips only the selected one is replaced; a single clip is the whole video.
    $('compFromLibrary').onclick=()=>fromLibrary({title:T('Choose a picture or video'),types:['image','video'],input:'compBackground',
        done:file=>clipSequence.length>1?replaceClip({path:file.full_path,name:file.name}):chooseHeld('compLibrary',file)});
    $('clipFromLibrary').onclick=()=>fromLibrary({title:T('Choose a picture or video'),types:['image','video'],input:'seqUploadInput',
        done:file=>addClips([{path:file.full_path,name:file.name,duration:0}])});
    $('videoFile').onchange=act(async()=>{const file=$('videoFile').files[0];if(file){const f=new FormData();f.append('video',file);await create(f);}$('videoFile').value='';});
    $('newSong').onclick=()=>$('songDialog').showModal();
    $('cancelSong').onclick=()=>$('songDialog').close();
    $('createSong').onclick=act(async()=>{
        const song=$('songFile').files[0];if(!song&&!chosenSong)throw Error(T('Choose your song first.'));
        const form=new FormData();if(song)form.append('audio',song);else form.append('audio_path',chosenSong.path);form.append('shape',$('songShape').value);form.append('color',$('songColor').value);form.append('visualizer',$('songVisualizer').checked);
        const bg=$('songBackground').files[0];
        if(bg)form.append('background',bg);
        else if(songBehind){
            form.append('background_path',songBehind.path);
            if(selectedStock.song?.path===songBehind.path && selectedStock.song?.provenance) form.append('stock_provenance',JSON.stringify(selectedStock.song.provenance));
        }
        $('createSong').disabled=true;
        try {await create(form);$('songDialog').close();} finally {$('createSong').disabled=false;}
    });
    // The audio visualizer lives only in the caption style (one visualizer, previewed live and exported as ASS bars).
    const compositionKeys=['shape','color','fit','x','y','blur','dim','overlay','opacity','zoom','brightness','contrast','saturation','video_filter','vignette','film_grain','sharpen','chromatic','background_speed','transition_in','transition_out','keyframe_end_x','keyframe_end_y','start','end','offset','volume','fade_in','fade_out','noise_cancel','voice_isolation','audio_effect','background_volume','ducking','loop','background_start','background_duration','sequence_transition','sequence_transition_duration','music_volume','music_start','music_duration','music_offset','music_fade_in','music_fade_out','music_loop','music_ducking','music_audio_effect','music_noise_cancel','music_voice_isolation','rest','grade','volume_line','follow'];
    const compositionChecks=['loop','ducking','vignette','noise_cancel','voice_isolation','music_loop','music_ducking','music_noise_cancel','music_voice_isolation'], compositionStrings=['shape','color','fit','overlay','video_filter','audio_effect','music_audio_effect','sequence_transition','rest','grade','volume_line','follow'];
    function fillComposition(settings) {
        for(const key of compositionKeys) {
            const input=$('comp_'+key);
            if(!input) continue;
            if(compositionChecks.includes(key)) input.checked=!!settings[key];
            else if(settings[key]!==undefined) input.value=settings[key];
        }
        // A project from before 1.3.0 has none, and the box may still hold those of the project before it.
        $('comp_grade').value=settings.grade||'';
        $('comp_volume_line').value=settings.volume_line||'';
        $('comp_follow').value=settings.follow||'';
        crop?.draw();
        colourPanel?.draw();
        syncRangeBadges();
        syncMusicMixerUi();
    }
    function compositionValue(key) {
        const input=$('comp_'+key);
        if(!input) return compositionChecks.includes(key)?false:compositionStrings.includes(key)?'':0;
        if(compositionChecks.includes(key)) return input.checked;
        if(compositionStrings.includes(key)) return input.value;
        return Number(input.value);
    }
    function compositionSettings() {
        return Object.fromEntries(compositionKeys.map(key=>[key,compositionValue(key)]));
    }
    /** Show the settings for what is selected: caption style, video, sound, or something being added. */
    function switchDock(name) {
        showPane(name);
        if(name==='style') toolbar.pick(current()?'line':'');
        else if(name==='video') toolbar.pick('clip');
        else if(name==='layer') toolbar.layerPicked(true);
        else toolbar.open(name==='stock'?'addclip':'music');
    }
    /** Bring one pane to the front, without changing what the toolbar takes for selected. */
    function showPane(name,sound='add',selectedPane=name) {
        const changed=activePane!==selectedPane;
        activePane=selectedPane;showSoundOf(sound);
        document.querySelectorAll('[data-dock-pane]').forEach(p=>p.classList.toggle('active',p.dataset.dockPane===name));
        if(changed) {const panes=document.querySelector('.panes');if(panes)panes.scrollTop=0;}
        if(name==='stock') {
            const shape=$('comp_shape').value||project?.studio?.settings?.shape;
            if(['portrait','landscape','square'].includes(shape)) $('stockOrientation').value=shape;
            syncStockKeyStatus();
        }
        if(name==='layer') layerEditor.drawPanel();
    }
    /** The sound wave was clicked: show the main sound's volume and effects. */
    function pickMainSound() {
        if(!project?.studio) return;
        showPane('audio','main');toolbar.pick('sound');
        const panes=document.querySelector('.panes');if(panes)panes.scrollTop=0;
        drawTimeline();
    }
    /** The Sound panel is about one thing at a time: the 'main' sound of the project, the added 'music', or picking a song to 'add'. */
    function showSoundOf(what) {
        soundPicked=what;$('soundHead').textContent={main:T('Main sound'),music:T('Music'),add:T('Add music')}[what];
        $('mainSound').hidden=$('soundBars').hidden=what!=='main';$('multiAudioCard').hidden=what!=='music';$('musicPick').hidden=what!=='add';
        $('musicReplaces').hidden=!project?.studio?.assets?.music;
    }
    const soundEffectKeys=['noise_cancel','voice_isolation','audio_effect'],soundFiles=new Map();
    /**
     * The file that holds one of the project's sounds with its effects, or null when it has none or while the app still makes it.
     * The app makes such a file once for each choice. `of` is the main sound, the added music, or the file of a layer.
     */
    function soundWithEffects(of,source,chosen,done) {
        if(!source||source.has_audio===false||!chosen.noise_cancel&&!chosen.voice_isolation&&(chosen.audio_effect||'none')==='none') return {file:null};
        const pid=project.id,wanted=JSON.stringify([pid,source.file,chosen.noise_cancel,chosen.voice_isolation,chosen.audio_effect]);
        if(!soundFiles.has(wanted)) {
            const entry={file:null,waiting:true};
            soundFiles.set(wanted,entry);
            entry.ready=api(`/api/captions/${pid}/sound-with-effects`,'POST',{of,...chosen}).then(({file})=>{entry.file=file;},()=>{
                entry.failed=true;setTimeout(()=>soundFiles.delete(wanted),5000);  // it may work a little later
            }).then(()=>{entry.waiting=false;});
        }
        const entry=soundFiles.get(wanted);
        if(entry.waiting&&done) entry.ready.then(done);
        return entry;
    }
    function noteEffect(id,entry) {
        $(id).hidden=!entry.waiting&&!entry.failed;
        $(id).textContent=entry.failed?T('The preview could not play this effect. It is still in the exported video.'):T('Preparing the sound…');
    }
    const effectsOf=(holder,before='')=>Object.fromEntries(soundEffectKeys.map(key=>[key,holder?.[before+key]]));
    /** Play the main sound and the added music with the effects that are chosen for each. */
    function syncSoundEffect() {
        const assets=project?.studio?.assets||{};
        const main=soundWithEffects('audio',assets.audio,effectsOf(project?.style),syncSoundEffect);
        const music=soundWithEffects('music',assets.music,effectsOf(project?.studio?.settings,'music_'),syncSoundEffect);
        video.soundFile=main.file;musicFileWithEffects=music.file;
        noteEffect('soundEffectNote',main);noteEffect('musicEffectNote',music);
    }
    let musicFileWithEffects=null;
    /** An effect was chosen. A video that still plays as one finished file changes to its clips, because only those can sound different. */
    async function soundEffectChosen() {
        syncSoundEffect();
        if(!video.live&&project?.studio) await applyChanges();
    }
    $('soundLane').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();pickMainSound();}};
    /** Pictures and videos on top of the main video: captions_layer_editor.js draws them and changes them through this. */
    const person=CaptionPerson.mount({project:()=>project,busy:()=>busy,unsaved:()=>dirty||applying,used:()=>CaptionPerson.used(project,styleOf,rowStyle),api,act,say,job,compose:()=>applyChanges()});
    const layerEditor=CaptionLayerEditor.mount({
        personThere:()=>!$('stagePerson').hidden,
        video,api,media,say,save,snapTime,
        project:()=>project,
        busy:()=>busy,
        snaps:()=>$('snapTimeline').checked,
        imitated:name=>cssVideoFilters[name]||'',
        withEffects:layer=>soundWithEffects(layer.media,project.layer_media[layer.media],effectsOf(layer)).file,
        captionStyle:()=>({greek_match:false,...project.style}),
        fonts:()=>[...$('font').options].map(option=>[option.textContent,option.value,option.parentNode?.label]),
        pane:()=>activePane,
        openPane:switchDock,
        panelDrawn:()=>{if(activePane==='layer')toolbar.layerPicked();},
        placingCaption:()=>positionMode,
        dragging:value=>{dragging=value;},
        redrawTimeline:drawTimeline,
        remember:before=>pushUndo({kind:'layers',state:before}),
        changed:layersChanged,
        working:words=>{setBusy(true);say(words);},
        idle:()=>setBusy(false),
        job:(what,options)=>job(what,options),
        openTool:name=>toolbar.open(name),
        plainBehind,putBehind,
        /** The app answered with the project as it is now, perhaps with a job still running. */
        adopt:next=>{project=next;dirty=false;refresh();if(project.state==='busy')poll();},
    });
    crop=CaptionCrop.mount({
        api,act,say,project:()=>project,busy:()=>busy||!project,film:()=>video.film,
        size:()=>{const node=video.node;return node&&(node.tagName==='IMG'?[node.naturalWidth,node.naturalHeight]:[node.videoWidth,node.videoHeight/(node.src.includes('personview_')?2:1)]);},
        frame:()=>[project?.width||9,project?.height||16],assets:()=>project?.studio?.assets||{},
        settings:()=>({x:50,y:50}),pause:()=>video.pause(),redraw:()=>drawCaption(),
        /** Clips can only be looked at whole when they play themselves. */
        ready:async()=>{if(!video.live&&project?.studio)await applyChanges();},
    });
    /** Drawing on the preview: captions_drawing.js. A finished drawing becomes a layer. */
    const drawing=CaptionDrawing.mount({project:()=>project,busy:()=>busy,pause:()=>video.pause(),keep:(file,quiet)=>layerEditor.addDrawing(file,quiet),run:work=>work().catch(e=>say(e.message,true))});
    /** The tools under the picture: captions_toolbar.js shows those of what is selected. */
    const layout=CaptionLayout.mount();
    toolbar=CaptionToolbar.mount({
        media,showPane,
        layer:()=>layerEditor.chosen().layer,
        openPanel:()=>layout.panel(true),
        layers:()=>layerEditor.chosen().count,
        letGoOfLayers:()=>layerEditor.letGo(),
        canKeepSound:()=>!$('keepSound').hidden,
        /** Where the volume of the selected clip is: with the 'main' sound, on its 'own', or nowhere for a picture. */
        clipSound:()=>{
            const item=clipSequence[selectedClip];
            return !item||ownsMainSound(item)?'main':isPictureClip(item)?'':'own';
        },
        /** Whether what happens between clips, and after the last one, can be chosen. */
        plainBehind,
        clipIsVideo:()=>{const item=clipSequence[selectedClip];return Boolean(item?!isPictureClip(item):project?.studio?.assets?.background?.kind==='video');},
        freeze:()=>freezeClip(),reverse:()=>reverseClip(),copyClip:()=>copyClip(),
        severalClips:()=>clipSequence.length>1||clipSequence.some(item=>!ownsMainSound(item)),
        redraw:drawTimeline,
        shown:tool=>{
            // The panel starts with every line each time it opens, so that a choice made for one line is never forgotten there.
            if(tool==='style') {$('styleScope').value='all';styleRow=nextRow||'original';nextRow='';fillSelection();}
            if(tool!=='shape') crop?.letGo();
            if(tool==='draw') drawing.open(); else drawing.close();
            if(tool==='better') betterTools.show();
            if(tool==='framing') framingTools.show();
            if(tool==='curve') curveTools.show();
            if(tool==='points') layout.timeline(true);  // its points are on the timeline
            showScope();colourPanel?.refresh(tool);document.body?.classList.toggle('other-pane',toolbar?.kind()!=='line');setTimeout(drawTimeline,0);},
    });
    /** Where to look at a clip's colours: a picture itself, or the small frames of a video. */
    function clipPicture(index=selectedClip) {
        const key=clipSequence[index]?.asset||'background',asset=project?.studio?.assets?.[key];
        if(!asset) throw Error(T('Add a video or picture first.'));
        return {url:asset.kind==='image'?media(asset.view||asset.file):`/api/captions/${project.id}/strip/${key}`};
    }
    const simpleColours=['brightness','contrast','saturation'];
    const setSimple=values=>{for(const key of simpleColours) $('comp_'+key).value=String(values?.[key]??(key==='brightness'?0:1));syncRangeBadges();};
    colourPanel=CaptionColourPanel.mount({
        act,say,clipPicture,setSimple,
        busy:()=>busy||!project,
        simple:()=>Object.fromEntries(simpleColours.map(key=>[key,compositionValue(key)])),
        node:()=>video.node,
        filterTables:()=>filterTables,
        tableWith:name=>{const chosen=filterFor(name),settings=compositionSettings();return CaptionColour.table({tone:CaptionPlayer.tone(settings),grade:CaptionColour.parse(settings.grade),filter:chosen?.table,offset:chosen?.offset});},
        onClip:()=>toolbar?.kind()==='clip'&&clipSequence.length>0,
        clips:()=>clipSequence.map((item,index)=>({index,name:item.name||T('Clip {number}',{number:index+1}),own:index===selectedClip})),
        match:()=>clipSequence[selectedClip]?.match,
        setMatch:match=>{changeClips(clips=>{if(match)clips[selectedClip].match=match;else delete clips[selectedClip].match;});colourPanel.refresh('colour');},
    });
    /** The selected clip as it plays, with its block on the timeline. */
    function clipHere() {
        if(!clipSequence.length) syncSequenceFromProject(true);
        const clips=cutClips(),index=Math.min(selectedClip,clips.length-1),block=plannedClips().find(one=>one.index===index);
        return clips[index]&&block?{index,item:clips[index],block}:null;
    }
    /** Better copies of a clip: captions_better.js. */
    const betterTools=CaptionBetter.mount({
        act,project:()=>project,busy:()=>busy||!project,
        api:(what,body)=>api(`/api/captions/${project.id}/${what}`,'POST',body),
        job:(what,options)=>job(what,options),
        clip:()=>{
            const here=project?.studio?clipHere():null;
            if(!here||isPictureClip(here.item)) return null;
            const {index,item,block}=here,speed=Number(item.speed)||1,second=Number(item.source_start)||0,asset=project.studio.assets[item.asset];
            return {index,id:`${project.id} ${index} ${item.asset} ${second}`,asset:item.asset,second,speed,length:Math.round(block.duration*speed*1000)/1000,better:item.better,
                fits:Boolean(CaptionPlayer.betterCopy({...item,duration:block.duration},asset,$('comp_loop').checked&&!isLinked(item)))};
        },
        change:(index,better)=>{changeClips(clips=>{if(!clips[index])return;if(better)clips[index].better=better;else delete clips[index].better;});say(better?T('Your clip is better now. Compare with Undo and Redo.'):T('The clip shows its own pictures again.'));betterTools.show();},
    });
    /** A clip's own zoom and position: captions_framing.js. */
    const framingTools=CaptionFraming.mount({
        busy:()=>busy||!project,
        clip:()=>{const here=project?.studio?clipHere():null;return here&&{index:here.index,id:`${project.id} ${here.index} ${here.item.asset} ${Number(here.item.source_start)||0}`,frame:here.item.frame||null};},
        place:()=>({x:compositionValue('x'),y:compositionValue('y')}),
        stacked:()=>Boolean(crop?.now(compositionSettings())?.stacked),
        follows:()=>Boolean(crop?.now(compositionSettings())),
        open:()=>toolbar?.tool()==='framing'&&activePane==='video'&&Boolean(video.live),
        size:()=>video.fitting(),
        preview:(index,frame)=>video.framed?.(index,Math.max(1,cutClips().length),frame),
        change:(index,frame)=>changeClips(clips=>{if(!clips[index])return;if(frame)clips[index].frame=frame;else delete clips[index].frame;}),
        /** Put the red line on the beginning or the end of the clip, so that the framing that is changed is the one that is seen. */
        goTo:(end,inside=false)=>{
            const block=clipHere()?.block;
            if(!block) return;
            video.pause();
            if(inside&&video.currentTime>=block.start&&video.currentTime<block.start+block.duration) return;
            video.currentTime=end?Math.max(block.start,block.start+block.duration-.04):block.start+.001;
        },
    });
    /** A speed that changes inside the clip: captions_curve.js. The app makes that once as a file of its own. */
    const curveTools=CaptionCurve.mount({
        busy:()=>busy||!project,
        api:(what,body)=>api(`/api/captions/${project.id}/${what}`,'POST',body),
        clip:()=>{
            const here=project?.studio?clipHere():null;
            if(!here||isPictureClip(here.item)) return null;
            const {index,item,block}=here,speed=Number(item.speed)||1,second=Number(item.source_start)||0,asset=project.studio.assets[item.asset],length=Math.round(Math.min(block.duration*speed,(asset?.length||Infinity)-second)*1000)/1000;
            const clip={index,asset:item.asset,second,length,source:length,block:block.duration,linked:isLinked(item),id:[project.id,index,asset?.file,second,length].join(' ')},made=asset?.made_of;
            if(made?.kind!=='curve') return clip;
            // It is changed from the pictures it was made of; of a clip that was trimmed since then, only from its own part of them.
            const [from,to]=[second,second+length].map(time=>CaptionCurve.plays(made.points,made.length,time)/made.length);
            return {...clip,source:(to-from)*made.length,points:from<.002&&to>.998?made.points:CaptionCurve.cut(made.points,from,to),smooth:made.smooth};
        },
        make:(clip,{points,smooth,takes})=>{
            changeClips(clips=>{
                const item=clips[clip.index],{better,...kept}=clipSound(item);
                clips[clip.index]={name:item.name||project.name,duration:Math.round(takes*1000)/1000,speed:1,make:{kind:'curve',asset:item.asset,second:clip.second,length:clip.length,points,smooth},...kept};
            });
            sayAfter=steadyBeats().length&&clip.index<clipSequence.length-1&&Math.abs(takes-clip.block)>.02?T('Your clip follows the speed curve now. It has another length, so the clips after it moved. Cut on the beat again puts them back on the beat.')
                :T('Your clip follows the speed curve now.');
        },
    });
    const FREEZE_SECONDS=2;
    /** Let the clip stand still at the red line for two seconds, and go on after that. */
    function freezeClip() {
        const here=clipHere(),time=video.currentTime;
        if(!here||busy) return;
        const {index,item,block}=here,into=time-block.start,left=block.duration-into;
        if(into<0||left<0) {say(T('Move the red line inside the clip first.'),true);return;}
        const still={name:item.name||project.name,duration:FREEZE_SECONDS,speed:1,make:{kind:'freeze',asset:item.asset,second:Math.round(((Number(item.source_start)||0)+into*(Number(item.speed)||1))*1000)/1000}};
        changeClips(clips=>{
            const made=CaptionTiming.freezeSequence(clips,index,into,block.duration,still);
            clips.splice(0,clips.length,...made.clips);selectedClip=made.at;
        });
        sayAfter=(T('The picture stands still here for {seconds} seconds. Drag its end to change that.',{seconds:FREEZE_SECONDS}));
    }
    /** Let the clip run backwards, with its sound. The app makes that once as a file of its own. */
    function reverseClip() {
        const here=clipHere();
        if(!here||busy) return;
        const {index,item,block}=here,speed=Number(item.speed)||1,length=Math.round(block.duration*speed*1000)/1000;
        if(length>600) {say(T('Up to 10 minutes can run backwards. Split the clip first.'),true);return;}
        const spoken=isLinked(item)&&project.cues.some(cue=>cue.end>block.start&&cue.start<block.start+block.duration);
        changeClips(clips=>{
            const {better,...kept}=clipSound(item);  // a better copy of it runs forwards
            const turned={name:item.name||project.name,duration:block.duration,speed,make:{kind:'reverse',asset:item.asset,second:Number(item.source_start)||0,length},...kept};
            clips[index]=turned;
            if(isLinked(item)) hearClip(turned);
        });
        if(spoken) sayAfter=(T('Backwards nobody understands the words, so the captions of this part are gone. Undo brings them back.'));
    }
    function copyClip() {
        const here=clipHere();
        if(!here||busy) return;
        if(clipSequence.length>=100) {say(T('A video can have up to {count} clips.',{count:100}),true);return;}
        changeClips(clips=>{clips.splice(here.index+1,0,{...here.item,duration:here.block.duration});clips[here.index].duration=here.block.duration;selectedClip=here.index+1;});
        say(T('The copy is right after the clip.'));
    }
    /** Put another picture or video in the place of one of several clips. It takes the clip's length. */
    async function replaceClip(item) {
        const pid=project.id;item.length=isPictureClip(item)?0:Math.round(await clipLength(item)*1000)/1000;
        const here=clipHere();
        if(!here||busy||project.id!==pid) return;
        const own=isLinked(here.item);
        changeClips(clips=>{
            clips[here.index]={...item,duration:Math.round((item.length?Math.min(item.length,here.block.duration):here.block.duration)*1000)/1000};
            if(own&&!isPictureClip(item)) hearClip(clips[here.index]);
        });
        sayAfter=(own?T('Clip replaced, together with its sound and captions. Undo brings them back.'):T('Clip replaced.'));
    }
    /** Bring the clips' own sound and the added sounds to the loudness of the main sound. */
    async function evenLoudness() {
        if(!project||busy) return;
        say(T('Listening to how loud each sound is…'));
        const pid=project.id,heard=await api(`/api/captions/${pid}/loudness`);
        if(project?.id!==pid||busy) return;
        const main=compositionValue('volume'),target=heard.audio!==undefined&&main>0?heard.audio+20*Math.log10(main):-16;
        const gain=loud=>10**((target-loud)/20),spoken=clipSequence.filter(item=>!isLinked(item)&&!item.muted&&heard[item.asset]!==undefined&&!ownsMainSound(item));
        const layers=(project.layers||[]).filter(layer=>!layer.muted&&!layer.locked&&heard[layer.media]!==undefined);
        const shared=compositionValue('background_volume')>0?Math.min(2,Math.max(0,...spoken.map(item=>gain(heard[item.asset])))):0;
        if(!shared&&!layers.length) {say(T('There is only one sound here, so there is nothing to even out.'));return;}
        if(shared) {
            changeClips(clips=>{
                $('comp_background_volume').value=String(Math.round(shared*100)/100);
                for(const item of clips) if(spoken.some(one=>one.asset===item.asset&&!item.linked&&!item.muted)) item.volume=Math.round(Math.min(1,gain(heard[item.asset])/shared)*100)/100;
            });
        }
        if(layers.length) layerEditor.setVolumes(Object.fromEntries(layers.map(layer=>[layer.id,Math.round(Math.min(1,gain(heard[layer.media]))*100)/100])));
        say(T('All sounds are about equally loud now. Added music stays as it was.'));
    }
    document.querySelectorAll('[data-even]').forEach(button=>{button.onclick=act(evenLoudness);});
    $('saveCover').onclick=act(async()=>{video.pause();await finishChanges();await job('render',{preview:true,cover:true,quality:'high',start:video.currentTime,skip_unapproved:true});pendingPreview=false;});
    soundTools=CaptionSound.mount({
        act,say,
        busy:()=>busy||!project,
        duration:()=>project?.duration||0,
        editing:()=>toolbar?.tool()==='points'&&toolbar.kind()==='sound',
        /** The pieces of the main sound; a finished video that was never changed plays its one piece from the beginning. */
        pieces:()=>video.live&&video.pieces.length?video.pieces:(project?.studio?.tracks||[]).flatMap(track=>track.kind==='audio'?track.clips.filter(clip=>clip.asset==='audio'):[])
            .map(clip=>({start:clip.start,duration:clip.duration,second:clip.source_offset||0,speed:clip.speed||1})),
        time:()=>video.currentTime,moveTo:time=>{video.currentTime=time;},play:()=>video.play(),pause:()=>video.pause(),
        add:file=>layerEditor.addFile(file),addEffect:name=>layerEditor.addEffect(name),addOwnSound:id=>layerEditor.addOwnSound(id),api,fromLibrary,
    });
    video.addEventListener('ended',()=>soundTools.finish());
    video.addEventListener('seeked',()=>crop.draw());  // what is said about the clip there
    // The preview alone, as large as the screen allows. Esc, or the button again, goes back.
    const alone=()=>document.body.classList.contains('previewAlone');
    function showAlone(on) {
        document.body.classList.toggle('previewAlone',on);
        $('fullScreen').textContent=on?T('Back to the editor'):T('Full screen');
        if(on) document.documentElement.requestFullscreen?.().catch(()=>{}); else if(document.fullscreenElement) document.exitFullscreen();
        requestAnimationFrame(()=>{fitVideo();drawCaption();});
    }
    $('fullScreen').onclick=()=>showAlone(!alone());
    document.addEventListener('fullscreenchange',()=>{if(!document.fullscreenElement&&alone()) showAlone(false); else fitVideo();});
    /** One bar covers every change that needs the video to be rebuilt. */
    function compositionPending() {
        if(!project?.studio||compFilledSource===null) return false;
        const now=compositionSettings();
        const before=savedComposition?JSON.parse(savedComposition):now;
        return sequenceHasChanges()||clearMusicPending
            ||uploadInputIds.some(id=>$(id)?.files?.length)||['compLibrary','musicLibrary'].some(id=>$(id)?.value)
            ||$('compClear').checked
            ||Object.keys(now).some(key=>!(key in liveStyleKeys)&&now[key]!==before[key]);
    }
    const liveStyleKeys=Object.fromEntries(['video_filter','vignette','film_grain','sharpen','chromatic','noise_cancel','voice_isolation','audio_effect'].map(k=>[k,true]));
    function syncApplyBar() {
        const pending=compositionPending();
        $('applyBar').hidden=!pending||applying||project.state==='busy';  // the app is at it already
        return pending;
    }
    function drawComposition() {
        const studio=project?.studio;
        $('restoreComposition').disabled=busy||!project?.composition_backup;
        $('restoreNarrationBtn').hidden=!project?.narration_backup;
        $('recoverEdits').disabled=busy||!readDraft('captions');
        if($('sequenceBar')) $('sequenceBar').hidden=!studio;
        syncSequenceFromProject(false);
        drawSequenceLists();
        const linked=clipSequence.some(isLinked),pieces=linked||Boolean(studio?.settings?.sound?.length);
        // Where your own video or a song in pieces plays, its clips say what is heard; a start and an end for the whole would mean nothing.
        for(const id of ['comp_start','comp_end']) $(id).parentElement.hidden=pieces||Boolean(studio?.as_linked);
        $('comp_offset').parentElement.hidden=pieces;
        $('seqBeats').hidden=linked;$('seqBeatsWhy').hidden=!linked;
        $('comp_loop').parentElement.hidden=linked;
        // A clip has its own speed and beginning, so these only count while there is none.
        for(const id of ['comp_background_speed','comp_background_start','comp_background_duration']) $(id).parentElement.hidden=clipSequence.length>0;
        if(studio && compFilledSource!==`${project.id}:${sourceKey()}`) {
            compFilledSource=`${project.id}:${sourceKey()}`;
            const draft=readDraft('composition');
            fillComposition(studio.settings);savedComposition=JSON.stringify(compositionSettings());
            if(draft?.source===sourceKey()) fillComposition(draft.settings);
            const prov=studio.assets.background?.provenance;
            const musicAsset=studio.assets.music;
            $('compositionAssets').textContent=[prov?T('Video: {name} ({license})',{name:translateMessage(prov.attribution),license:translateMessage(prov.license)}):'',musicAsset?T('Music: {name}',{name:musicAsset.file}):''].filter(Boolean).join('. ');
            $('alignStart').value=0;
            $('alignEnd').value=project.duration.toFixed(3);
            const lDraft=readDraft('lyrics');
            if(lDraft?.text) {
                $('lyrics').value=lDraft.text;
                if(lDraft.language)$('alignLanguage').value=lDraft.language;
                if(lDraft.start!==undefined)$('alignStart').value=lDraft.start;
                if(lDraft.end!==undefined)$('alignEnd').value=lDraft.end;
            } else $('lyrics').value='';
        }
        syncMusicMixerUi();
        document.querySelectorAll('[data-filter-pill]').forEach(b=>b.classList.toggle('active',b.dataset.filterPill===(project?.style?.video_filter||'none')));
        $('compositionSummary').textContent=(project?.missing_assets||[]).length?T('Missing files: {names}',{names:project.missing_assets.join(', ')}):'';
        syncApplyBar();
    }
    for(const key of compositionKeys) if($('comp_'+key)) $('comp_'+key).onchange=()=>{
        if(!project)return;
        rememberVideo();
        storeDraft('composition',{source:sourceKey(),settings:compositionSettings()});
        syncMusicMixerUi();drawCaption();drawTimeline();applySoon();
    };
    // Number boxes and sliders show what they will do while you drag.
    document.querySelectorAll('.settingsPanel .slide input[id^="comp_"]').forEach(input=>input.addEventListener('input',()=>{syncRangeBadges();drawCaption();}));
    const bindMixerSlider=(rangeId,compId,valId)=>{
        if(!$(rangeId)||!$(compId)) return;
        $(rangeId).oninput=()=>{
            $(compId).value=$(rangeId).value;
            if($(valId)) $(valId).textContent=`${Math.round(Number($(rangeId).value)*100)}%`;
            drawTimeline();
            syncLiveMusicToVideo(false);
        };
        $(rangeId).onchange=()=>$(compId).dispatchEvent(new Event('change'));
    };
    bindMixerSlider('mixerMainVolRange','comp_volume','mixerMainVolVal');
    bindMixerSlider('mixerMusicVolRange','comp_music_volume','mixerMusicVolVal');
    bindMixerSlider('mixerClipVolRange','comp_background_volume','mixerClipVolVal');
    document.querySelectorAll('[data-shape-pill]').forEach(btn=>{
        btn.onclick=act(async()=>{
            const shape=btn.dataset.shapePill;
            if($('comp_shape')) {$('comp_shape').value=shape;$('comp_shape').dispatchEvent(new Event('change'));}
            document.querySelectorAll('[data-shape-pill]').forEach(b=>b.classList.toggle('active',b.dataset.shapePill===shape));
        });
    });
    if($('clearMusicBtn')) $('clearMusicBtn').onclick=()=>{
        if($('musicFile')) $('musicFile').value='';
        if($('musicLibrary')) $('musicLibrary').value='';
        rememberVideo();clearMusicPending=true;showSoundOf('add');
        scheduleUploadDraft();syncMusicMixerUi();drawTimeline();applySoon();
    };
    $('resetCompositionDraft').onclick=()=>{
        if(!project?.studio)return;
        clearUploadInputs();fillComposition(project.studio.settings);syncSequenceFromProject(true);drawSequenceLists();storeDraft('composition',null);storeDraft('sequence',null);drawCaption();};
    async function finishCompositionSubmission() {
        const submitted=readDraft('composition-submission');
        if(!submitted||project.state==='busy')return;
        // A completed composition gets a new source; a failed job retains the old one.
        if(project.state==='ready'&&sourceKey()!==submitted.source) {
            await adoptChanges(true);
        }
        storeDraft('composition-submission',null);
    }
    /** The app has put a change in the video: what waits in the page is done. */
    async function adoptChanges(copied=false) {
        // A song that was just added is selected, so its volume and effects are at hand.
        if(songAdded&&project.studio.assets.music) {songAdded=false;showPane('audio','music');toolbar.pick('music');}
        clearTimeout(uploadDraftTimer);
        clearUploadInputs();clearMusicPending=false;
        storeDraft('composition',null);storeDraft('sequence',null);
        syncSequenceFromProject(true);fillComposition(project.studio.settings);
        if(copied) await saveUploadDraft();
    }
    /** Put a change of the clips or the settings in the video now. The bar with the button shows only when that fails. */
    function applySoon() {
        if(!project?.studio||!compositionPending()) return;
        if(applying) {againSoon=true;return;}
        if(!busy) applyChanges().catch(e=>{say(e.message,true);});
    }
    /** Send what has changed. The app answers at once, or, when a new file has to be copied first, with a job. `restore` is a state that undo puts back. */
    async function applyChanges({restore=null}={}) {
        if(!project||busy||applying)return;
        const was=sourceKey();
        applying=true;$('applyBar').hidden=true;
        const pid=project.id;
        let sent=()=>{};
        try {
            do await save(); while(dirty);  // an edit can still have come in while this one was being saved
            stopAuditionMusic();
            const form=restore?restoringForm(restore):changesForm(),copies=!restore&&newFilesWait();
            // From here on the captions and layers can go on changing. What the app is not told yet is told right after its answer.
            let told=generation;
            const before=undoKinds.video.read(),step=history[history.length-1];
            sending=new Promise(resolve=>{sent=resolve;});
            if(copies) {
                video.pause();setBusy(true);say(T('Getting your clips ready…'));
                // Keep retryable drafts until the new files are in the project.
                clearTimeout(uploadDraftTimer);await saveUploadDraft();
                storeDraft('composition',{source:sourceKey(),settings:compositionSettings()});
                storeDraft('composition-submission',{source:sourceKey()});
            }
            let answer=await api(`/api/captions/${pid}/composition`,'POST',form),failed=null;
            while(answer.state!=='busy'&&(pressing||told!==generation)) {
                if(pressing) {await new Promise(resolve=>setTimeout(resolve,40));continue;}  // something is being dragged: wait for where it ends
                const now=generation;
                try {answer=await api(`/api/captions/${pid}/composition`,'POST',meanwhileForm(before,answer));told=now;}
                catch(error) {failed=error;break;}
            }
            if(project?.id!==pid) return;
            const line=current()?.id,late=unsaved();
            if(told!==before.generation&&!restore) keepStepsInOrder(step,late);
            project=answer;firstChange=false;
            if(project.state==='busy'&&!copies) {storeDraft('composition',{source:was,settings:compositionSettings()});storeDraft('composition-submission',{source:was});}
            if(project.state==='busy') {dirty=false;applying=false;sent();sending=null;refresh();poll();return;}
            if(failed) carryOver(late); else {dirty=false;storeDraft('captions',null);}
            const typingIn=document.activeElement,caret=typesWords(typingIn)?[typingIn.selectionStart,typingIn.selectionEnd]:null;
            storeDraft('composition-submission',null);
            const later=againSoon&&{clips:clipSequence,settings:compositionSettings()};
            await adoptChanges();
            const found=project.cues.findIndex(cue=>cue.id===line);
            selected=found>=0?found:Math.min(Math.max(selected,project.cues.length?0:-1),project.cues.length-1);
            applying=false;sent();sending=null;mountVideo();refresh();
            if(sayAfter&&project.state==='ready') {say(sayAfter);sayAfter='';}
            if(caret) {typingIn.focus?.();try{typingIn.setSelectionRange?.(...caret);}catch{}}  // whoever is typing goes on typing
            if(failed) {markUnsaved();throw failed;}
            if(later) {clipSequence=later.clips;fillComposition(later.settings);drawSequenceLists();applySoon();}
        } catch(error) {
            if(applying) {applying=false;setBusy(false);syncApplyBar();drawTimeline();}
            undoPresses.clear();
            throw error;
        } finally {againSoon=false;sent();sending=null;undoPresses.run();}
    }
    /** What was changed in the captions and layers while the app was putting a change of the clips in: it moves them to the new clips too. */
    function meanwhileForm(before,answer) {
        const form=new FormData(),now=unsaved(),settings=copy(answer.studio.settings);
        for(const key of Object.keys(liveStyleKeys)) if(now.style[key]!==undefined) settings[key]=now.style[key];
        form.append('revision',answer.revision);form.append('settings',JSON.stringify(settings));
        form.append('from',JSON.stringify({...before,...now,assets:filesOf(before.assets)}));
        return form;
    }
    /** For undo it is as if those edits had been made first: they were made on the clips as they were before. */
    function keepStepsInOrder(step,late) {
        const at=history.indexOf(step);
        if(at<0||step.kind!=='video') return;
        const meanwhile=history.splice(at+1);
        history.splice(at,1,...meanwhile,...(meanwhile.length?[{kind:'video',state:{...step.state,cues:late.cues,layers:late.layers}}]:[step]));
    }
    /** The second answer failed: keep at least the words, looks and translations that were typed. Their times belong to the old clips. */
    function carryOver(late) {
        const lines=new Map(late.cues.map(cue=>[cue.id,cue]));
        for(const cue of project.cues) {const typed=lines.get(cue.id);if(typed)Object.assign(cue,typed,{start:cue.start,end:cue.end,words:typed.text===cue.text?cue.words:[]});}
        Object.assign(project,{style:late.style,translation_settings:late.translation_settings});
    }
    const filesOf=assets=>Object.fromEntries(Object.entries(assets).map(([key,{file,name}])=>[key,{file,...(name?{name}:{})}]));
    function restoringForm(state) {
        const form=new FormData();
        form.append('revision',project.revision);form.append('settings',JSON.stringify(state.settings));
        form.append('restore',JSON.stringify({assets:filesOf(state.assets),
            cues:state.cues,layers:state.layers,held:state.held}));
        return form;
    }
    const newFilesWait=()=>clipSequence.some(item=>item.file||item.path||item.make)||uploadInputIds.some(id=>$(id)?.files?.length)||['compLibrary','musicLibrary'].some(id=>$(id)?.value);
    function changesForm() {
        const settings=compositionSettings();
        const bg=$('compBackground').files[0];
        const libBg=$('compLibrary').value;
        const clearBg=$('compClear').checked||(clipSequence.length===0&&!bg&&!libBg);
        const uploadFiles=[];
        let seqPayload=[];
        if(!clearBg && !((bg||libBg) && clipSequence.every(clip=>clip.asset==='background'))) {
            seqPayload=clipSequence.map(item=>{
                const dur=Math.max(0,Number(item.duration)||0);
                const spd=Math.max(0.25,Math.min(4.0,Number(item.speed)||1));
                if(item.file) {
                    const idx=uploadFiles.length;
                    uploadFiles.push(item.file);
                    return {upload_index:idx,name:item.name,duration:dur,speed:spd,source_start:Number(item.source_start)||0,...clipSound(item)};  // (a new file is never linked)
                }
                if(item.path) {
                    return {path:item.path,name:item.name,duration:dur,speed:spd,source_start:Number(item.source_start)||0,...clipSound(item),...(item.provenance?{provenance:item.provenance}:{})};
                }
                if(item.make) return {make:item.make,name:item.name,duration:dur,speed:spd,source_start:0,...clipSound(item)};
                return {asset:item.asset,name:item.name,duration:dur,speed:spd,source_start:Number(item.source_start)||0,...clipSound(item),...(item.linked?{linked:true}:{})};
            });
        }
        settings.sequence=seqPayload;
        const form=new FormData();
        form.append('revision',project.revision);
        form.append('settings',JSON.stringify(settings));
        uploadFiles.forEach(f=>form.append('clip_files',f));
        if(bg)form.append('background',bg);
        else if(libBg){
            form.append('background_path',libBg);
            if(selectedStock.composition?.path===libBg && selectedStock.composition?.provenance) form.append('stock_provenance',JSON.stringify(selectedStock.composition.provenance));
        }
        form.set?.('settings',JSON.stringify(settings));
        {
            const audio=$('compAudio').files[0];
            const music=$('musicFile')?.files?.[0],musicLib=$('musicLibrary')?.value||'';
            if(audio)form.append('audio',audio);
            if(music)form.append('music',music);
            else if(musicLib)form.append('music_path',musicLib);
            form.append('clear_music',clearMusicPending&&!music&&!musicLib);
        }
        form.append('clear_background',clearBg);
        if(firstChange) form.append('keep',true);  // "Go back" leads to the video as it was when it was opened
        return form;
    }
    $('applyComposition').onclick=act(()=>applyChanges());
    const PICTURE_SECONDS=5;
    /** How long a new clip's file is, or 0 when the window cannot tell. */
    function clipLength(item) {
        return new Promise(resolve=>{
            const probe=document.createElement('video'),url=item.file?URL.createObjectURL(item.file):`/api/preview_file?path=${encodeURIComponent(item.path)}`;
            const done=()=>{clearTimeout(timer);const length=Number.isFinite(probe.duration)?probe.duration:0;probe.removeAttribute('src');if(item.file)URL.revokeObjectURL(url);resolve(length);};
            const timer=setTimeout(done,8000);
            probe.preload='metadata';probe.onloadedmetadata=probe.onerror=done;probe.src=url;
        });
    }
    /** Put new clips behind the others. On a song that is being filled each comes at its own length; otherwise clips share the time evenly. */
    async function addClips(items) {
        const pid=project?.id,linked=cutClips().some(isLinked),open=linked||leavesOpen();
        if(open) for(const item of items) {
            item.length=isPictureClip(item)?0:Math.round(await clipLength(item)*1000)/1000;
            item.duration=item.length||PICTURE_SECONDS;
        }
        if(!project||project.id!==pid||busy) return;
        let room=linked?Infinity:plannedTime().total-clipSequence.reduce((sum,item)=>sum+(Number(item.duration)||0),0),behind=0;
        changeClips(clips=>{
            for(const item of items) {
                if(open) {if(room<.2) behind++; else item.duration=Math.round(Math.min(item.duration,room)*1000)/1000;room-=item.duration;}
                clips.push(item);
            }
            // Beside your own video a new clip is heard, as nothing else sounds there. On a song it stays silent.
            if(linked) for(const item of items) if(!isPictureClip(item)) hearClip(item);
            selectedClip=clips.length-items.length;
        });
        switchDock('video');drawTimeline();
        say(behind?T('The song is full, so a new clip lies behind its end. Trim or reorder clips to show it.')
            :items.length===1?T('Added {name}.',{name:items[0].name}):T('Added {count} clips.',{count:items.length}),behind>0);
    }
    function handleClipUpload(input) {
        if(!input?.files?.length) return;
        const items=Array.from(input.files,file=>({file,name:file.name,duration:0}));
        input.value='';
        return addClips(items);
    }
    if($('seqUploadInput')) $('seqUploadInput').onchange=act(()=>handleClipUpload($('seqUploadInput')));
    if($('seqEvenSplit')) $('seqEvenSplit').onclick=()=>{
        if(clipSequence.some(isLinked)) return;
        changeClips(clips=>clips.forEach(c=>{c.duration=0;}));
        say(T('Every clip now has the same length.'));
    };
    function splitClipAtPlayhead() {
        if(!project) {
            say(T('Open a video project to split clips.'), true);
            return;
        }
        if(!clipSequence.length) {
            syncSequenceFromProject(true);
        }
        if(!clipSequence.length) {
            say(T('No clips in sequence to split. Add clips or background first.'), true);
            return;
        }
        const whole = cutClips(), {total, origin} = plannedTime(), filled = whole.reduce((sum, clip) => sum + (Number(clip.duration) || total), 0);
        const totalDuration = leavesOpen() ? Math.min(total, filled) : total;  // open time after the last clip is no clip
        const currTime = (Number(video.currentTime) || 0) - origin;
        if(currTime < 0.1 || currTime > totalDuration - 0.1) {
            say(T('Playhead must be inside the video to split (at least 0.1s from start/end).'), true);
            return;
        }

        try {
            const split=CaptionTiming.splitSequence(whole,totalDuration,currTime,$('comp_loop').checked&&!whole.some(isLinked));
            rememberVideo();clipSequence=split;selectedClip=split.findIndex((c,i)=>split.slice(0,i+1).reduce((n,x)=>n+x.duration,0)>currTime);
            if(split.some(isLinked)) $('comp_loop').checked=false;
            clipsChanged();switchDock('video');drawTimeline();
            say(T('Clip split.'));
        } catch(error) { say(error.message,true); }

    }
    if($('splitClip')) $('splitClip').onclick=()=>splitClipAtPlayhead();
    if($('snapTimeline')) $('snapTimeline').addEventListener('change',()=>drawTimeline());
    let writtenOut={looks:'',from:0};  // the clips that cutting on the beat wrote out last, and how many there were before
    if($('seqSyncBeats')) $('seqSyncBeats').onclick=act(async()=>{
        if(!project?.duration || clipSequence.length < 2) {
            say(T('Add at least 2 clips to sequence to cut to the beat.'), true);
            return;
        }
        if(clipSequence.some(isLinked)) return;
        const pid=project.id;
        await loadBeats();
        if(project?.id!==pid||clipSequence.some(isLinked)) return;
        const every=Number($('seqBeatEvery').value), beats=every?steadyBeats():beatTimes();
        if(!beats.length) {
            say(T('No steady beat was found in this sound, so your clips stay as they are.'), true);
            return;
        }
        const from=writtenOut.looks===CaptionTiming.looksOf(clipSequence).join()?writtenOut.from:0;
        const clips=CaptionTiming.onTheBeat(clipSequence,{beats,total:project.duration,every,loop:$('comp_loop').checked,from});
        if(!clips) {
            say(T('Your clips do not all fit before the end at this pace. Choose fewer beats.'), true);
            return;
        }
        rememberVideo();
        writtenOut={looks:CaptionTiming.looksOf(clips).join(),from:from||(clips.length>clipSequence.length?clipSequence.length:0)};
        clipSequence=clips;
        clipsChanged();
        say(T('Clips now change on the beat.'));
    });



    async function syncStockKeyStatus() {
        try {
            const prov=$('stockProvider').value;
            if(prov==='youtube'||prov==='mixkit') {
                $('stockKeySummary').textContent=T('No key needed');
                if($('stockKeyDetails')) $('stockKeyDetails').open=false;
                return;
            }
            const keys=await api('/api/captions/stock/keys');
            $('stockKeySummary').textContent=keys[prov]?T('API key saved'):T('This site needs a free API key');
            if($('stockKeyDetails')) $('stockKeyDetails').open=!keys[prov];
        } catch {}
    }
    $('stockProvider').onchange=syncStockKeyStatus;
    $('saveStockKey').onclick=act(async()=>{
        const prov=$('stockProvider').value, key=$('stockApiKey').value.trim();
        await api('/api/captions/stock/keys','POST',{[prov]:key});
        $('stockApiKey').value='';
        await syncStockKeyStatus();
        $('stockStatus').textContent=key?T('{site} API key saved on this PC.',{site:prov.toUpperCase()}):T('{site} API key cleared.',{site:prov.toUpperCase()});
    });
    async function runStockSearch() {
        $('stockStatus').textContent=T('Searching…');
        $('stockSearch').disabled=true;
        try {
            const payload={
                provider:$('stockProvider').value,
                kind:$('stockKind').value,
                orientation:$('stockOrientation').value,
                max_duration:Number($('stockMaxDuration').value||0),
                query:$('stockQuery').value,
                api_key:$('stockApiKey').value.trim()
            };
            const data=await api('/api/captions/stock/search','POST',payload);
            if(payload.api_key){$('stockApiKey').value='';syncStockKeyStatus();}
            const grid=$('stockResults');grid.replaceChildren();
            if(!data.results?.length){$('stockStatus').textContent=T('Nothing found. Try another word or shape.');return;}
            $('stockStatus').textContent=T('{count} found. Point at one to play it.',{count:data.results.length});
            data.results.forEach(item=>{
                const card=document.createElement('div');card.className='stockCard';
                if(item.kind==='video' && item.provider!=='youtube') {
                    const vid=document.createElement('video');
                    vid.src=item.download_url;vid.poster=item.preview_url;vid.muted=true;vid.loop=true;vid.playsInline=true;vid.preload='none';
                    vid.onmouseenter=()=>vid.play?.().catch(()=>{});
                    vid.onmouseleave=()=>{vid.pause?.();};
                    card.append(vid);
                } else {
                    const img=document.createElement('img');img.src=item.preview_url;img.alt=translateMessage(item.title);img.loading='lazy';
                    card.append(img);
                }
                const title=document.createElement('strong');title.textContent=translateMessage(item.title);title.style.fontSize='12px';
                const meta=document.createElement('small');
                const link=document.createElement('a');link.href=item.source_url;link.target='_blank';link.rel='noopener noreferrer';link.textContent=translateMessage(item.attribution);
                meta.append(link, ` · ${item.width}×${item.height} · ${translateMessage(item.license)}`);
                const useBtn=document.createElement('button');useBtn.type='button';useBtn.className='primary';useBtn.textContent=T('Add');
                let addedCount=0;
                useBtn.onclick=act(async()=>{
                    useBtn.disabled=true;useBtn.textContent=T('Downloading…');
                    try {
                        const saved=await api('/api/captions/stock/download','POST',item);
                        await refreshLibraries();
                        selectedStock.composition=saved;
                        await addClips([{path:saved.path,name:saved.name,duration:0,provenance:saved.provenance}]);
                        addedCount++;
                        say(T('Added {name}.',{name:`${saved.name} (${translateMessage(saved.provenance.attribution)})`}));
                    } finally {
                        useBtn.disabled=false;
                        useBtn.textContent=addedCount?T('Added. Add again'):T('Add');
                    }
                });
                card.append(title,meta,useBtn);grid.append(card);
            });
        } finally {$('stockSearch').disabled=false;}
    }
    $('stockSearch').onclick=act(runStockSearch);
    $('stockQuery').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();$('stockSearch').click();}};
    async function grabSocialClip(inputEl, btnEl) {
        const url=(inputEl?.value||'').trim();
        if(!url) throw Error(T('Paste a TikTok, Instagram Reel, or YouTube Short URL first.'));
        const origText=btnEl.textContent;
        btnEl.disabled=true; btnEl.textContent=T('Getting it…');
        say(T('Downloading the clip…'));
        try {
            const saved=await api('/api/captions/stock/grab-url','POST',{url});
            inputEl.value='';
            await refreshLibraries();
            if(project?.studio) {
                await addClips([{path:saved.path,name:saved.title||saved.name,duration:0}]);
            } else {
                songBehind={path:saved.path,name:saved.name};showSongChoices();
                say(T('Saved {name} to your downloads.',{name:saved.title||saved.name}));
            }
        } finally {
            btnEl.disabled=false; btnEl.textContent=origText;
        }
    }
    if($('grabClipBtn')) $('grabClipBtn').onclick=act(()=>grabSocialClip($('grabClipUrl'),$('grabClipBtn')));
    if($('grabClipUrl')) $('grabClipUrl').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();$('grabClipBtn').click();}};

    $('restoreComposition').onclick=act(async()=>{
        if(!project||!confirm(T('Restore the previous composition and its captions? The current version will become the restore point.')))return;
        await save();video.pause();project=await api(`/api/captions/${project.id}/restore-composition`,'POST',{revision:project.revision});history=[];future=[];undoPresses.clear();selected=0;mountVideo();refresh();
    });
    $('duplicateProject').onclick=act(async()=>{
        if(!project)return;await save();video.pause();
        const data=await api(`/api/captions/${project.id}/duplicate`,'POST',{revision:project.revision});await load(data.id);
    });
    $('recoverEdits').onclick=act(()=>{
        const draft=readDraft('captions');if(!draft)return;
        if(!confirm(T('Recover this browser’s unsaved caption draft? Review it before saving; it may be older than your current project.')))return;
        CaptionTiming.validate(draft.data.cues,project.duration);checkpoint();
        // A layer comes back only while its file is still in the project.
        const layers=(draft.data.layers||project.layers).filter(layer=>project.layer_media[layer.media]);
        Object.assign(project,draft.data,{layers});selected=0;changed();refresh();
    });
    $('openLibrary').onclick=()=>fromLibrary({title:T('Choose a video'),types:['video'],input:'videoFile',done:async file=>{const f=new FormData();f.append('path',file.full_path);await create(f);}});
    $('projects').onchange=act(async()=>{if($('projects').value)await load($('projects').value);});
    $('reload').onclick=act(async()=>{if(!project)return;if(dirty&&!confirm(T('Discard unsaved edits and reload the saved project?')))return;dirty=false;await load(project.id);});
    $('save').onclick=act(save);
    /** Pausing right after pressing Play rejects the play promise; that is not an error worth showing. */
    async function startVideo() {
        try {await video.play();} catch(error) {if(error.name!=='AbortError') throw error;}
    }
    $('play').onclick=act(async()=>{if(video.paused)await startVideo();else video.pause();});
    video.onplay=()=>{$('play').textContent=T('Pause');stopAuditionMusic();syncLiveMusicToVideo(true);};
    video.onpause=()=>{$('play').textContent=T('Play');syncLiveMusicToVideo(false);};
    video.addEventListener?.('seeking',()=>syncLiveMusicToVideo(true));
    video.addEventListener?.('seeked',()=>syncLiveMusicToVideo(true));
    video.addEventListener?.('ratechange',()=>syncLiveMusicToVideo(false));
    video.addEventListener?.('ended',()=>syncLiveMusicToVideo(false));
    $('speed').onchange=()=>{video.playbackRate=Number($('speed').value);syncLiveMusicToVideo(false);};
    function syncSafeGuides(source='select') {
        const safe=$('safe'), preset=$('safePreset'), guides=$('guides'), label=$('safeZoneLabel');
        if(!guides) return;
        let mode=preset?preset.value:(safe?.checked?'tiktok':'off');
        if(source==='checkbox'){
            mode=safe?.checked?(mode==='off'?'tiktok':mode):'off';
            if(preset) preset.value=mode;
        } else if(safe){
            safe.checked=mode!=='off';
        }
        guides.hidden=mode==='off';
        guides.setAttribute('data-safe-mode',mode);
        if(label) label.textContent=mode==='shorts'?T('YouTube Shorts Safe Zone'):mode==='frame'?T('10% Broadcast Safe Area'):T('TikTok / Reels Safe Zone');
    }
    $('safe').onchange=()=>syncSafeGuides('checkbox');
    if($('safePreset')) $('safePreset').onchange=()=>syncSafeGuides('select');
    /** Dragging moves the red line. `onClick` is called too when the pointer was let go where it was pressed. */
    function bindTimelineScrub(el,onClick) {
        if(!el) return;
        el.onpointerdown=e=>{
            if(!project?.duration||busy) return;
            e.preventDefault();e.stopPropagation();video.pause();
            const scrub=ev=>{
                const rect=$('timeline').getBoundingClientRect();
                if(!rect.width) return;
                const frac=Math.max(0,Math.min(1,(ev.clientX-rect.left)/rect.width));
                video.currentTime=frac*project.duration;
                drawCaption();
            };
            if(el.id==='soundLane'&&soundTools?.press(e)) return;
            el.setPointerCapture?.(e.pointerId);
            scrub(e);
            let moved=false;
            el.onpointermove=ev=>{moved=moved||Math.abs(ev.clientX-e.clientX)>3;scrub(ev);};
            const done=()=>{el.onpointermove=null;el.onpointerup=null;el.onpointercancel=null;};
            el.onpointerup=()=>{done();if(!moved)onClick?.();};
            el.onpointercancel=done;
        };
    }
    bindTimelineScrub($('timelineRuler'));bindTimelineScrub($('soundLane'),pickMainSound);
    // An empty spot on any other lane moves the playhead too.
    for(const id of ['blocks','romBlocks','trBlocks','videoTrackLane','audioTrackLane']) if($(id)) $(id).onclick=e=>{
        if(e.target!==e.currentTarget||!project)return;
        const rect=e.currentTarget.getBoundingClientRect();video.currentTime=(e.clientX-rect.left)/rect.width*project.duration;
    };
    bindTimelineScrub($('playheadBadge'));
    function tick() {
        video.tick();
        if(project){
            if($('loop').checked && current() && !video.paused && (video.currentTime>=current().end || video.currentTime<current().start))video.currentTime=current().start;
            $('time').textContent=shortTime(video.currentTime)+' / '+shortTime(project.duration);
            placePlayhead();followPlayback();
            drawCaption();placeCaptionHandle();
            syncLiveMusicToVideo(false);
        }
        layerEditor.tick();
        requestAnimationFrame(tick);
    }
    document.querySelectorAll('.settingsPanel input[type="range"]').forEach(inp=>{
        if(inp.nextElementSibling?.classList?.contains('rangeVal')) return;
        const span=document.createElement('span');
        span.className='rangeVal';
        span.textContent=rangeBadgeText(inp.id, inp.value);
        inp.insertAdjacentElement?.('afterend', span);
    });
    /** Which row of the captions the Style panel changes: the lyrics ('original'), the sing-along line or the translation. */
    let styleRow='original',nextRow='';
    const scoped=new Set(['behind','font','size','color','highlight','outline','outline_color','shadow','shadow_color','position','background','background_color','background_opacity','word_box','alignment','horizontal','box_width','line_spacing','letter_spacing','box_padding','box_radius','translation_gap','animation','glow']);
    const oneLine=()=>$('styleScope').value==='selected'?current():null;
    const isScoped=key=>Boolean(oneLine()&&(scoped.has(key)||styleRow!=='original'&&ROW_LOOK.includes(key)));
    /** The look that the panel shows. */
    const seenStyle=(line=oneLine())=>rowStyle(line?styleOf(project.style,oneLine()):project.style,styleRow);
    /** Give the row that is being styled something of its own, in every line or in the selected one. `null` takes it away again. */
    function writeLook(look) {
        const base=oneLine()?(current().style_override??={}):project.style,own={...base.rows?.[styleRow]};
        for(const [key,value] of Object.entries(look)) {
            if(styleRow==='translation'&&TRANSLATION_OWN[key]) {if(value!==null) base[TRANSLATION_OWN[key]]=value;else if(oneLine()) delete base[TRANSLATION_OWN[key]];else base[TRANSLATION_OWN[key]]=key==='size'?3.5:'#dddddd';}
            else if(value===null) delete own[key]; else own[key]=value;
        }
        const rows={...base.rows,[styleRow]:own};
        if(!Object.keys(own).length) delete rows[styleRow];
        if(Object.keys(rows).length||!oneLine()) base.rows=rows; else delete base.rows;
    }
    /** Which rows there are to style. */
    const rowsHere=()=>['original',...(project?.style?.romanize?['romanized']:[]),...(document.body?.classList.contains('has-translation')||project?.style?.track_mode&&project.style.track_mode!=='original'?['translation']:[])];
    /** Show the parts of the panel that this row has. */
    function showRow() {
        const here=rowsHere();
        if(!here.includes(styleRow)) styleRow='original';
        $('rowTabs').hidden=here.length<2;
        for(const button of document.querySelectorAll('[data-row]')) {
            button.hidden=!here.includes(button.dataset.row);
            button.classList.toggle('active',button.dataset.row===styleRow);button.setAttribute('aria-pressed',String(button.dataset.row===styleRow));
        }
        const placed=styleRow==='original'||ownPlace(oneLine()?styleOf(project.style,oneLine()):project.style,styleRow);
        for(const part of document.querySelectorAll('[data-rows]')) part.classList.toggle('offRow',!part.dataset.rows.split(' ').includes(styleRow)||part.dataset.rows.includes('placed')&&!placed);
        $('row_place').checked=styleRow!=='original'&&placed;
    }
    for(const button of document.querySelectorAll('[data-row]')) button.onclick=()=>{styleRow=button.dataset.row;fillSelection();showScope();};
    $('row_place').onchange=()=>{
        if(!project||busy) return;
        // It starts where it is easy to see: the translation at the top, the sing-along line in the middle.
        const place=$('row_place').checked?{position:styleRow==='translation'?20:50,horizontal:50,alignment:'center'}:{position:null,horizontal:null,alignment:null};
        edit(()=>writeLook(place));fillSelection();
    };
    $('rowReset').onclick=()=>{if(!project||busy)return;edit(()=>writeLook(Object.fromEntries(ROW_LOOK.map(key=>[key,null]))));fillSelection();showScope();};
    /** Open the Style of one row, as a press on its row of the timeline does. */
    function openRow(kind) {
        nextRow=kind;toolbar.open(toolbar.kind()==='line'?'allstyle':'style');
    }
    for(const [id,kind] of [['captionsLabel','original'],['romanLabel','romanized'],['translationLabel','translation']]) $(id).onclick=()=>{if(project?.cues.length) openRow(kind);};
    for(const key of styleKeys) {
        const updateStyle=()=>{
            if(!project||busy)return;
            const val=styleChecks.includes(key)?$(key).checked:styleNumbers.includes(key)?Number($(key).value):$(key).value;
            const previous=seenStyle(isScoped(key))[key];
            syncRangeBadges();
            if(previous===val)return;
            edit(()=>{
            if(['line_spacing','letter_spacing','box_width','horizontal','alignment','box_padding','box_radius','translation_gap'].includes(key)){project.style.layout_enabled=true;$('layout_enabled').checked=true;}
            if(styleRow!=='original'&&ROW_LOOK.includes(key)) writeLook({[key]:val});
            else if(isScoped(key)){current().style_override??={};current().style_override[key]=val;}
            else{
                project.style[key]=val;
                // An older project keeps Roboto for its Greek words until its font is chosen again.
                if(key==='font')project.style.greek_match=true;
            }
            const compMirror=key.startsWith('visualizer')?null:$('comp_'+key);
            if(compMirror) {if(styleChecks.includes(key))compMirror.checked=!!val;else compMirror.value=val;}
            if(key==='video_filter') document.querySelectorAll('[data-filter-pill]').forEach(b=>b.classList.toggle('active',b.dataset.filterPill===val));
            if(key==='animation') triggerAnimationPreview(val);
            },false);
            // The list and timeline show the translation in the chosen language.
            if(key==='translation_language'||key==='track_mode'||key==='romanize'){drawList();drawTimeline();fillSelection();}
            if(key==='translation_language') loadTranslators();
            if(soundEffectKeys.includes(key)) soundEffectChosen().catch(e=>say(e.message,true));
        };
        $(key).oninput=updateStyle; $(key).onchange=updateStyle;
    }
    /** The corner handle on the caption: drag it to make the text bigger or smaller. */
    const sizeHandle=$('captionHandle');
    function captionBox() {
        const box=$('caption');
        if(!box?.textContent||!document.createRange) return null;
        const range=document.createRange();range.selectNodeContents(box);
        const r=range.getBoundingClientRect();return r.width?r:null;
    }
    function placeCaptionHandle() {
        if(!sizeHandle) return;
        // While a layer is being worked on, only the layer shows corners to drag.
        const box=project&&!busy&&video.paused&&activePane!=='layer'?captionBox():null;
        sizeHandle.hidden=!box;
        if(!box) return;
        const stage=$('stage').getBoundingClientRect();
        sizeHandle.style.left=Math.min(stage.width-9,box.right-stage.left+6)+'px';
        sizeHandle.style.top=Math.min(stage.height-9,box.bottom-stage.top+4)+'px';
    }
    if(sizeHandle) sizeHandle.onpointerdown=event=>{
        const box=captionBox();if(!box||busy)return;
        event.preventDefault();event.stopPropagation();sizeHandle.setPointerCapture?.(event.pointerId);
        const cx=(box.left+box.right)/2,cy=(box.top+box.bottom)/2,reach=e=>Math.hypot(e.clientX-cx,e.clientY-cy);
        const from=Math.max(12,reach(event)),one=oneLine(),before=snapshot(),was=one?styleOf(project.style,one):project.style;
        const sizes={size:Number(was.size),translation_size:Number(was.translation_size)||3.5},sung=was.rows?.romanized?.size;
        const larger=(size,scale)=>Math.round(Math.max(2,Math.min(12,size*scale))*4)/4;
        let moved=false;
        sizeHandle.onpointermove=e=>{
            const scale=reach(e)/from;moved=true;
            const target=one?(one.style_override??={}):project.style;
            for(const key of Object.keys(sizes)) target[key]=larger(sizes[key],scale);
            if(sung) target.rows={...target.rows,romanized:{...target.rows?.romanized,size:larger(sung,scale)}};
            $('size').value=seenStyle().size;syncRangeBadges();drawCaption();
        };
        const finish=()=>{sizeHandle.onpointermove=sizeHandle.onpointerup=sizeHandle.onpointercancel=null;if(moved){pushUndo(before);changed();}};
        sizeHandle.onpointerup=finish;sizeHandle.onpointercancel=finish;
    };
    let positionMode=false;
    $('placeCaption').onclick=()=>{positionMode=!positionMode;$('placeCaption').textContent=positionMode?T('Click or drag on the preview…'):T('Place text on preview');};
    $('stage').addEventListener('pointerdown',event=>{
        const onCaption=$('caption')&&(event.target===$('caption')||$('caption').contains?.(event.target));
        if((!positionMode&&!onCaption)||!project||busy)return;
        event.preventDefault();video.pause();
        const before=snapshot(),rect=$('stage').getBoundingClientRect();
        const startClientX=event.clientX,startClientY=event.clientY;
        // A row with a place of its own moves alone; the others stand on each other and move together.
        const shown=project.cues.find(c=>c.start<=video.currentTime&&c.end>video.currentTime),pressed=event.target.closest?.('[data-track]')?.dataset.track||'original';
        const kind=ownPlace(styleOf(project.style,oneLine()||shown),positionMode?styleRow:pressed)?positionMode?styleRow:pressed:'original';
        const line=oneLine()||(kind!=='original'&&ownPlace(shown?.style_override||{},kind)?shown:null),was=rowStyle(styleOf(project.style,line),kind);
        const startH=Number(was.horizontal??50),startP=Number(was.position??85);
        const directDrag=!positionMode&&onCaption;
        const guideX=$('snapGuideX'),guideY=$('snapGuideY'),hud=$('dragCoordHud');
        const update=e=>{
            let x=directDrag?(startH+(e.clientX-startClientX)/rect.width*100):((e.clientX-rect.left)/rect.width*100);
            let y=directDrag?(startP+(e.clientY-startClientY)/rect.height*100):((e.clientY-rect.top)/rect.height*100);
            const snapX=Math.abs(x-50)<2;
            if(snapX)x=50;
            const snapY50=Math.abs(y-50)<2,snapY85=Math.abs(y-85)<1.5;
            if(snapY50)y=50;else if(snapY85)y=85;
            const base=line?(line.style_override??={}):project.style;
            if(kind!=='original') base.rows={...base.rows,[kind]:{...base.rows?.[kind]}};
            const target=kind==='original'?base:base.rows[kind];
            target.horizontal=Math.round(Math.max(2,Math.min(98,x)));
            target.position=Math.round(Math.max(10,Math.min(95,y)));
            project.style.layout_enabled=true;
            if($('layout_enabled'))$('layout_enabled').checked=true;
            if(guideX){guideX.hidden=!snapX;guideX.style.left='50%';}
            if(guideY){guideY.hidden=!(snapY50||snapY85);guideY.style.top=(snapY50?50:85)+'%';}
            if(hud){hud.hidden=false;hud.textContent=`X ${target.horizontal}% · Y ${target.position}%`;}
            drawCaption();
        };
        const hideHud=()=>{if(guideX)guideX.hidden=true;if(guideY)guideY.hidden=true;if(hud)hud.hidden=true;};
        $('stage').setPointerCapture?.(event.pointerId);update(event);
        $('stage').onpointermove=update;
        $('stage').onpointerup=()=>{$('stage').onpointermove=null;$('stage').onpointerup=null;$('stage').onpointercancel=null;hideHud();pushUndo(before);changed();positionMode=false;$('placeCaption').textContent=T('Place text on preview');refresh();};
        $('stage').onpointercancel=()=>{$('stage').onpointermove=null;$('stage').onpointerup=null;$('stage').onpointercancel=null;hideHud();Object.assign(project,before);refresh();};
    });
    $('styleScope').onchange=()=>{fillSelection();showScope();};
    /** Whether a caption's row has a look of its own. */
    function hasOwnLook(cue,kind) {
        const own=cue.style_override||{},translation=Object.values(TRANSLATION_OWN);
        if(kind==='original') return Object.keys(own).some(key=>key!=='rows'&&!translation.includes(key));
        return Boolean(own.rows?.[kind])||kind==='translation'&&translation.some(key=>key in own);
    }
    function forgetOwnLook(cue,kind) {
        const own=cue.style_override;
        if(!own) return;
        for(const key of Object.keys(own)) if(kind==='original'?key!=='rows'&&!Object.values(TRANSLATION_OWN).includes(key):kind==='translation'&&Object.values(TRANSLATION_OWN).includes(key)) delete own[key];
        if(own.rows) {own.rows={...own.rows};delete own.rows[kind];if(!Object.keys(own.rows).length) delete own.rows;}
        if(!Object.keys(own).length) delete cue.style_override;
    }
    /** Say which lines the Style panel changes, and offer to bring lines with a look of their own back in line. */
    function showScope() {
        if(!project) return;
        const one=$('styleScope').value==='selected',line=current(),own=project.cues.filter(cue=>hasOwnLook(cue,styleRow)).length;
        showRow();
        for(const button of document.querySelectorAll('[data-scope]')) {
            const on=(button.dataset.scope==='selected')===one;
            button.classList.toggle('active',on);button.setAttribute('aria-pressed',String(on));
            if(button.dataset.scope==='selected') button.disabled=!line;
        }
        const short=line&&{text:line.text.length>40?line.text.slice(0,40)+'…':line.text};
        $('scopeNote').textContent=styleRow==='translation'?(one&&line?T('Only the translation of “{text}” changes.',short):T('Only the translation changes, in every line.'))
            :styleRow==='romanized'?(one&&line?T('Only the sing-along line of “{text}” changes.',short):T('Only the sing-along line changes, in every line.'))
            :one&&line?T('Only “{text}” changes.',short):own?Tn(own,'Every line changes, except {count} line with a look of its own.','Every line changes, except {count} lines with a look of their own.'):T('Every line of the video changes.');
        $('scopeSpread').hidden=one||!own;
        // The look that these lines have now is the marked one.
        const seen=seenStyle(),marks=styleRow==='original'?['font','size','color','background','outline']:['font','color','background','outline'];
        for(const button of document.querySelectorAll('[data-preset]')) {const look=presets[button.dataset.preset];button.classList.toggle('active',Boolean(look)&&marks.every(key=>seen[key]===(look[key]??presetReset[key])));}
        if(toolbar?.tool()==='style') $('toolHead').textContent=styleRow==='translation'?T('Style of the translation'):styleRow==='romanized'?T('Style of the sing-along line'):one&&line?T('Style of this line'):T('Style of all lines');
    }
    for(const button of document.querySelectorAll('[data-scope]')) button.onclick=()=>{$('styleScope').value=button.dataset.scope;$('styleScope').onchange();};
    $('scopeSpread').onclick=()=>{if(!project||busy)return;edit(()=>{for(const cue of project.cues) forgetOwnLook(cue,styleRow);});showScope();};
    $('clearLineStyle').onclick=()=>{if(current())edit(()=>{delete current().style_override;});};
    document.querySelectorAll('[data-filter-pill]').forEach(b=>{
        b.onclick=()=>{
            if(!project||busy) return;
            $('video_filter').value=b.dataset.filterPill;
            $('video_filter').onchange();
        };
    });
    const presetReset={behind:false,outline:2,outline_color:'#000000',shadow:0,shadow_color:'#000000',background:false,background_color:'#0a0c14',background_opacity:78,karaoke:false,cumulative:false,word_pop:false,word_box:false,animation:'none',glow:0};
    const presets={
        behind_me:{font:'TikTok Sans',size:24,color:'#e11d2e',highlight:'#ffffff',outline:0,position:45,behind:true},
        hormozi_box:{font:'Montserrat',size:6.4,color:'#ffffff',highlight:'#ffe600',outline:3.2,outline_color:'#000000',shadow:2.5,shadow_color:'#000000',position:78,karaoke:true,word_pop:true,word_box:true,animation:'bounce'},
        opus_emerald:{font:'Montserrat',size:6.0,color:'#ffffff',highlight:'#10b981',outline:3.0,outline_color:'#05070b',shadow:2,shadow_color:'#000000',position:80,karaoke:true,word_pop:true,word_box:true,animation:'pop'},
        holo_glass:{font:'Roboto',size:5.0,color:'#f8fafc',highlight:'#38bdf8',outline:0,shadow:1.5,shadow_color:'#020617',position:84,background:true,background_color:'#0f172a',background_opacity:72,karaoke:true,word_box:false,animation:'blur_in',glow:3},
        cyber_mirror:{font:'Montserrat',size:5.6,color:'#f5d0fe',highlight:'#22d3ee',outline:2.4,outline_color:'#1e1b4b',shadow:2,shadow_color:'#090a0f',position:80,karaoke:true,cumulative:true,word_pop:true,animation:'pop',glow:7},
        mrbeast_bold:{font:'Montserrat',size:6.8,outline:3.8,position:78,background:false,karaoke:true,cumulative:false,word_pop:true,animation:'pop',color:'#ffe600',highlight:'#ffffff'},
        cyberpunk_neon:{font:'Montserrat',size:5.5,outline:2.8,position:82,background:false,karaoke:true,cumulative:true,word_pop:true,animation:'typewriter',glow:8,color:'#00f0ff',highlight:'#ff0055'},
        frosted_vlog:{font:'Roboto',size:4.6,outline:0,position:86,background:true,karaoke:true,cumulative:false,word_pop:false,animation:'fade',color:'#f8f9fa',highlight:'#a5f3fc'},
        sunset_glow:{font:'Montserrat',size:5.4,outline:2.2,position:80,background:false,karaoke:true,cumulative:true,word_pop:true,animation:'slide_up',glow:6,color:'#ffffff',highlight:'#ff7b54'},
        neon_karaoke:{font:'Montserrat',size:5.5,outline:2.5,position:82,background:false,karaoke:true,cumulative:true,word_pop:true,color:'#ffffff',highlight:'#00f5d4'},
        cinematic_clean:{font:'Roboto',size:4.5,outline:1.5,position:88,background:true,karaoke:true,cumulative:false,word_pop:false,color:'#f8f9fa',highlight:'#ffd166'},
        bold_pop:{font:'Montserrat',size:6.5,outline:3.5,position:78,background:false,karaoke:true,cumulative:false,word_pop:true,color:'#ffffff',highlight:'#ffdc55'},
        minimalist_lyric:{font:'Roboto',size:4.25,outline:1,position:85,background:false,karaoke:true,cumulative:true,word_pop:false,color:'#e9ecef',highlight:'#bba6ff'},
        clean:{font:'Arial',size:5,outline:2,background:false,karaoke:false,cumulative:false,word_pop:false,color:'#ffffff'},
        bold:{font:'Impact',size:6,outline:3,background:false,karaoke:false,cumulative:false,word_pop:false,color:'#ffffff'},
        lyrics:{font:'Georgia',size:4.5,outline:1,background:false,karaoke:false,cumulative:false,word_pop:false,color:'#ffffff'},
        karaoke:{font:'Verdana',size:5,outline:2,karaoke:true,cumulative:false,word_pop:false,highlight:'#ffdc55'}
    };
    document.querySelectorAll('[data-preset]').forEach(b=>{
        const sample=b.querySelector?.('.presetSample'),look=presets[b.dataset.preset];
        if(!sample||!look) return;
        const text=document.createElement('span'),[first,second]=T('Say hello').split(' ');text.textContent=`${first} ${second}`;
        const line=(look.outline||0)*.7;
        Object.assign(text.style,{fontFamily:`"${look.font}",sans-serif`,fontWeight:['Montserrat','Verdana'].includes(look.font)?'800':'500',fontSize:(8+Math.min(look.size,7)*1.4)+'px',whiteSpace:'nowrap',
            color:look.color||'#ffffff',webkitTextStroke:`${line}px ${look.outline_color||'#000000'}`,paintOrder:'stroke fill',padding:'0 8px',borderRadius:'5px',lineHeight:'1.5'});
        if(look.word_box) Object.assign(text.style,{background:look.highlight});
        else if(look.background) Object.assign(text.style,{background:'rgba(10,12,20,.78)'});
        if(look.glow) text.style.textShadow=`0 0 ${look.glow+4}px ${look.highlight}`;
        if(look.karaoke&&!look.word_box) {const word=document.createElement('span');word.textContent=second;word.style.color=look.highlight;text.textContent=first+' ';text.append(word);}
        sample.replaceChildren(text);CaptionTitles.fit(sample);
    });
    document.querySelectorAll('[data-preset]').forEach(b=>b.onclick=()=>{
        const look=presets[b.dataset.preset];if(!look)return;
        // Letters are measured by the height of the video, so a tall video gets smaller ones for the same width.
        const chosen=look.behind&&project?.height>project?.width?{...look,size:10}:look;
        // A look goes to the lines that the panel says it changes.
        const line=toolbar?.tool()==='style'&&$('styleScope').value==='selected'?current():null,ofLine=['behind','font','size','color','highlight','outline','outline_color','shadow','shadow_color','position','background','background_color','background_opacity','word_box'];
        if(toolbar?.tool()==='style'&&styleRow!=='original') {
            // A row takes the letters and colours of a look, but keeps its size, its place and how it comes in.
            const look={...presetReset,...chosen};
            edit(()=>writeLook(Object.fromEntries(['behind','font','color','highlight','outline','outline_color','shadow','shadow_color','glow','background','background_color','background_opacity'].map(key=>[key,look[key]??project.style[key]]))));
        }
        else if(line) edit(()=>{const whole={...presetReset,...chosen};line.style_override={...line.style_override,...Object.fromEntries(ofLine.filter(key=>key in whole).map(key=>[key,whole[key]]))};});
        else edit(()=>Object.assign(project.style,presetReset,chosen,{greek_match:true}));
        document.querySelectorAll('[data-preset]').forEach(btn=>btn.classList.toggle('active',btn===b));
        if(chosen.animation&&chosen.animation!=='none'&&styleRow==='original')triggerAnimationPreview(chosen.animation);
        refresh();
    });
    $('saveStyle').onclick=act(()=>{if(project){localStorage.setItem('captionStyle',JSON.stringify({...project.style,...($('styleScope').value==='selected'?current()?.style_override||{}:{})}));say(T('Style saved in this browser.'));}});
    $('loadStyle').onclick=act(()=>{const s=JSON.parse(localStorage.getItem('captionStyle')||'null');if(!s)throw Error(T('Save a style first.'));edit(()=>{if($('styleScope').value==='selected'&&current()){const {track_mode,translation_language,hide_duplicate_translation,layout_enabled,...rest}=s;const allowed=['font','rows','size','color','highlight','outline','outline_color','shadow','shadow_color','position','background','background_color','background_opacity','word_box','alignment','horizontal','box_width','line_spacing','letter_spacing','box_padding','box_radius','translation_size','translation_color','translation_gap','animation','glow'];current().style_override=Object.fromEntries(Object.entries(rest).filter(([k])=>allowed.includes(k)));}else project.style={...s,greek_match:true};});refresh();});
    /** `greek` is false for a font without all Greek letters. The export draws Greek in the next font then, and so does the page. */
    function injectFontFace({family, url, greek}) {
        ownFonts.add(family);
        let tag = $('dynamicCustomFonts');
        if (!tag) {
            tag = document.createElement('style');
            tag.id = 'dynamicCustomFonts';
            document.head.appendChild(tag);
        }
        const rule = `@font-face { font-family: ${JSON.stringify(family)}; src: url(${JSON.stringify(url)}); font-display: swap;${greek===false?'unicode-range:U+0-36F,U+400-1EFF,U+2000-10FFFF;':''} }`;
        if (!tag.textContent.includes(`"${family}"`)) {
            tag.textContent += '\n' + rule;
        }
    }
    /** Fonts that this project uses and that are not on this PC any more. Those that the app can download are offered again. */
    let missingTold='';
    function offerMissingFonts() {
        const used=project?new Set(JSON.stringify([project.style,project.cues,project.layers,project.layer_media]).match(/"font":"[^"]+"/g)):new Set();
        const gone=[...$('font').options].filter(option=>used.has(`"font":${JSON.stringify(option.value)}`));
        const missing=gone.filter(option=>option.dataset?.download),own=gone.filter(option=>option.dataset?.missing);
        const box=$('fontMissing');box.hidden=!missing.length&&!own.length;$('fontAgain').hidden=!missing.length;
        if(box.hidden) return;
        const text=[missing.length&&T('This project uses a font that is not on this PC any more: {names}. Until it is back, another font is shown.',{names:missing.map(option=>option.dataset.download).join(', ')}),
            own.length&&T('A font of your own is not on this PC any more: {names}. Add it again or choose another one.',{names:own.map(option=>option.value).join(', ')})].filter(Boolean).join(' ');
        $('fontMissingText').textContent=text;
        const bring=act(async()=>{
            for(const option of missing) await getFont(option);
            offerMissingFonts();layerEditor.drawPanel();drawCaption();
            say(T('The font is back.'));
        });
        $('fontAgain').onclick=bring;
        if(missingTold===project.id) return;
        missingTold=project.id;say(text);
        if(!missing.length) return;
        const button=document.createElement('button');button.type='button';button.className='status-setup';button.textContent=T('Download it again');button.onclick=bring;
        $('status').append(' ',button);
    }
    async function getFont(option) {
        const family=option.value,name=option.dataset.download;
        say(T('Downloading the font {name}…',{name}));
        injectFontFace(await api('/api/captions/fonts/download','POST',{family}));
        delete option.dataset.download;option.textContent=name;
        await document.fonts.load(`20px "${family}"`,'爱あ').catch(()=>{});
    }
    /** A font that is not on this PC yet is downloaded when it is picked, and only then used. */
    async function downloadFont(select) {
        const family=select.value,option=fontOption(family),name=option.dataset.download,pid=project?.id;
        fillSelection();layerEditor.drawPanel();  // the font from before stays until this one is here
        await getFont(option);
        if(project?.id!==pid) return;
        layerEditor.drawPanel();
        select.value=family;select.dispatchEvent(new Event('change',{bubbles:true}));
        say(T('The font "{name}" is added and in use.',{name}));
    }
    for(const type of ['input','change']) document.addEventListener?.(type,event=>{
        if(!['font','layer_font'].includes(event.target.id)||!fontOption(event.target.value)?.dataset?.download) return;
        event.stopImmediatePropagation();event.stopPropagation();
        if(type==='change') act(()=>downloadFont(event.target))();
    },true);
    async function loadCustomFonts() {
        try {
            const res = await api('/api/captions/fonts');
            if (res.custom && Array.isArray(res.custom)) {
                res.custom.forEach(f => {
                    injectFontFace(f);
                    if (!Array.from($('font').options).some(o => o.value === f.family)) {
                        $('font').add(new Option(T('{name} (custom)',{name:f.family}), f.family));
                    }
                });
                if(project) fillSelection();
            }
        } catch {}
    }
    if ($('fontUploadInput')) {
        $('fontUploadInput').onchange = act(async () => {
            const file = $('fontUploadInput').files[0];
            if (!file) return;
            const fd = new FormData();
            fd.append('font_file', file);
            say(T('Uploading custom font…'));
            const res = await api('/api/captions/fonts/upload', 'POST', fd);
            if (res.family && res.url) {
                injectFontFace(res);
                let opt = Array.from($('font').options).find(o => o.value === res.family);
                if (!opt) {
                    opt = new Option(T('{name} (custom)',{name:res.family}), res.family);
                    $('font').add(opt);
                }
                delete opt.dataset?.missing;
                $('font').value = res.family;
                offerMissingFonts();
                if (project?.style) {
                    edit(() => { if(styleRow==='original') project.style.font = res.family; else writeLook({font:res.family}); }, false);
                    drawCaption();
                }
                say(T('The font "{name}" is added and in use.',{name:res.family}));
            }
            $('fontUploadInput').value = '';
        });
    }
    // Typing in one field is one undo step, not one per letter.
    let typing={key:'',at:0};
    function typingCheckpoint(key) {
        const now=clockNow();
        if(typing.key!==key||now-typing.at>1500) checkpoint();
        typing={key,at:now};
    }
    $('text').oninput=()=>{
        const c=current();if(!c||busy)return;
        typingCheckpoint(`text:${c.id}`);
        const value=$('text').value;
        if(CaptionTiming.normalizeWs(c.text)!==CaptionTiming.normalizeWs(value)){c.words=[];for(const tr of Object.values(c.translations||{}))tr.status='stale';}
        c.text=value;
        changed(false);
        growEditor();drawTimeline();drawTranslationReview(c);$('words').replaceChildren();$('wordLane').replaceChildren();
    };
    $('text').onchange=()=>{
        const c=current();if(!c)return;
        if(!c.text.trim()){say(T('A caption needs text. Use Delete to remove the line.'),true);return;}
        drawTimeline();drawList();
    };
    // Enter moves to the same field of the next line, so a whole song can be typed without the mouse.
    for(const id of ['text','romanText','sideTranslationText']) $(id).onkeydown=e=>{
        if(e.key!=='Enter'||e.shiftKey||e.isComposing)return;
        e.preventDefault();
        if(selected<project.cues.length-1){select(selected+1);focusEnd(id);}
    };
    /** Editor wrapper around CaptionTiming.setCueTranslation: one undo step, autosave, redraw. */
    async function writeTranslation(cue,lang,text,options={}) {
        if(!project||busy||!cue)return null;
        checkpoint();
        const record=await CaptionTiming.setCueTranslation(cue,lang,text,options);
        changed(false);
        drawList();fillSelection();
        return record;
    }
    if($('sideTranslationText')){
        // Writes are chained so a slower hash can never overwrite newer keystrokes.
        let sideWrite=Promise.resolve();
        $('sideTranslationText').oninput=()=>{
            const c=current();
            if(!c||busy)return;
            const lang=project?.style?.translation_language||'en';
            const val=$('sideTranslationText').value;
            typingCheckpoint(`tr:${c.id}:${lang}`);growEditor();
            sideWrite=sideWrite.then(async()=>{
                const line=()=>project.cues.includes(c)?c:project.cues.find(other=>other.id&&other.id===c.id);
                if(!line())return;
                await CaptionTiming.setCueTranslation(line(),lang,val,{status:'approved',locked:Boolean(val.trim()),note:''});
                changed(false);
                drawTimeline();if(current()===line())drawTranslationReview(line());
            }).catch(e=>say(e.message,true));
        };
        $('sideTranslationText').onchange=()=>{drawTimeline();drawList();drawCaption();};
    }
    $('romanText').oninput=()=>{
        const c=current();if(!c||busy)return;
        typingCheckpoint(`roman:${c.id}`);growEditor();
        const value=$('romanText').value.trim(),line=c.text.trim();
        // Emptying the field, or typing what the rules say, goes back to the automatic spelling.
        if(value&&value!==romanLines.get(line))c.romanized={text:value,source:line};else delete c.romanized;
        changed(false);
    };
    $('romanText').onchange=()=>{const c=current();if(c&&!$('romanText').value.trim())$('romanText').value=romanLine(c);drawList();drawCaption();};
    if($('keepTranslation')) $('keepTranslation').onclick=act(async()=>{
        const c=current(),lang=project?.style?.translation_language||'en',entry=c?.translations?.[lang];
        if(!entry?.text)throw Error(T('This line has no translation to keep.'));
        await writeTranslation(c,lang,entry.text,{status:'approved',locked:true,note:''});
        say(T('Translation kept.'));
    });
    $('anotherVersion').onclick=act(async()=>{
        const c=current(),lang=project.style.translation_language||'en',before=c?.translations?.[lang]?.text;
        if(!before||versionLoading)return;
        const key=versionKey(c,lang),id=project.id;
        versionLoading=key;drawVersion(c);
        say(T('Loading the other translation model. The first one is unloaded before that, so this can take a minute.'));
        try {
            await save();
            const result=await api(`/api/captions/${id}/another-version`,'POST',{cue_id:c.id,language:lang,current:before});
            if(project?.id!==id)return;
            if(result.text){versions.set(key,{text:result.text,from:T('{model} says',{model:result.model})});say('');}
            else say(T('Both translation models say the same for this line.'));
        } finally {versionLoading=null;drawVersion(current());}
    });
    $('useVersion').onclick=act(async()=>{
        const c=current(),lang=project.style.translation_language||'en',key=versionKey(c,lang),found=versions.get(key);
        if(!found||busy)return;
        // A repeated line, such as a chorus, that had the same translation changes with it. Locked lines survive Translate.
        const old=c.translations[lang].text,same=project.cues.filter(x=>x.text===c.text&&x.translations?.[lang]?.text===old);
        checkpoint();
        for(const line of same)await CaptionTiming.setCueTranslation(line,lang,found.text,{status:'approved',locked:true,note:''});
        for(const line of same)versions.set(versionKey(line,lang),{text:old,from:T('What it was before')});
        changed(false);drawTimeline();drawList();fillSelection();
        say([T('Changed. Translating again won’t replace it.'),same.length>1&&T('{count} lines with the same words changed.',{count:same.length})].filter(Boolean).join(' '));
    });
    $('closeVersion').onclick=()=>{const c=current();if(c){versions.delete(versionKey(c,project.style.translation_language||'en'));drawVersion(c);}};
    if($('retranslateLine')) $('retranslateLine').onclick=act(async()=>{
        await translateLine();
    });
    if($('showDuplicateTranslation')) $('showDuplicateTranslation').onchange=()=>{
        const c=current();if(!c)return;
        const show=$('showDuplicateTranslation').checked;
        edit(()=>{if(show)c.show_duplicate_translation=true;else delete c.show_duplicate_translation;},false);
        drawCaption();
    };
    for(const k of ['start','end']) $(k).onchange=()=>{if(current())timingEdit(()=>{current()[k]=Number($(k).value);current().words=[];});};
    $('setStart').onclick=()=>{if(current())timingEdit(()=>{current().start=video.currentTime;current().words=[];});};
    $('setEnd').onclick=()=>{if(current())timingEdit(()=>{current().end=video.currentTime;current().words=[];});};
    $('add').onclick=act(()=>{
        if(!project)return;const t=video.currentTime;
        if(project.cues.some(c=>c.start<=t&&c.end>t))throw Error(T('There is already a caption here. Move the red line to an empty spot first.'));
        const next=project.cues.find(c=>c.start>t),end=Math.min(t+2,next?.start??project.duration);
        if(end-t<.05)throw Error(T('There is no room for a caption here.'));
        $('getCaptions').hidden=true;switchDock('style');
        edit(()=>{const cue={start:t,end,text:T('New caption'),words:[]};project.cues.push(cue);project.cues.sort((a,b)=>a.start-b.start);selected=project.cues.indexOf(cue);});
    });
    $('delete').onclick=()=>{if(current())edit(()=>{project.cues.splice(selected,1);selected=Math.min(selected,project.cues.length-1);});};
    $('split').onclick=act(()=>{
        const c=current(),t=video.currentTime;if(!c||t<=c.start||t>=c.end)throw Error(T('Place the playhead inside the selected line.'));
        edit(()=>project.cues.splice(selected,1,...CaptionTiming.splitCaption(c,t,'cue_'+Date.now().toString(36)+'_'+Math.random().toString(36).slice(2))));
    });
    $('merge').onclick=()=>{const c=current(),next=project?.cues[selected+1];if(c&&next)edit(()=>project.cues.splice(selected,2,CaptionTiming.mergeCaptions(c,next)));};
    $('estimateWords').onclick=()=>{const c=current();if(c)timingEdit(()=>{const words=c.text.trim().split(/\s+/);c.words=words.map((text,i)=>({text,start:i===0?c.start:c.start+(c.end-c.start)*i/words.length,end:i===words.length-1?c.end:c.start+(c.end-c.start)*(i+1)/words.length}));c.karaoke={state:'estimated',note:'Evenly spaced estimates, not audio alignment'};say(T('Word timings are evenly spaced estimates for this line only. Play this line to see highlighting; adjust the timings while listening.'));});};
    $('shiftAll').onclick=act(()=>{
        if(!project)return;const shift=Number($('shift').value);
        if(!Number.isFinite(shift)||project.cues.some(c=>c.start+shift<0||c.end+shift>project.duration))throw Error(T('That shift would move captions outside the video.'));
        edit(()=>project.cues.forEach(c=>{c.start+=shift;c.end+=shift;c.words.forEach(w=>{w.start+=shift;w.end+=shift;});}));
    });
    if($('cueSearch')) $('cueSearch').oninput=()=>drawList();
    $('openTranslatorBtn').onclick=()=>{
        $('translationPanel').showModal?.();
        loadTranslators();
    };
    $('translatorChip').onclick=$('openTranslatorBtn').onclick;
    /** The best model depends on the language to translate into, and on the language of the song. */
    const translatorsFor=()=>[project?.style?.translation_language||'en',project?.id,Boolean(project?.cues?.length)].join(' ');
    function loadTranslators() {
        const wanted=translatorsFor();
        if(translationModelsLoaded===wanted) showTranslators();
        else {translationModelsLoaded=wanted;refreshTranslationModels();}
    }
    if($('toggleFindReplace')) $('toggleFindReplace').onclick=()=>{
        const bar=$('findReplaceBar');
        if(bar){bar.hidden=!bar.hidden;if(!bar.hidden)$('cueFindInput')?.focus?.();}
    };
    if($('cueReplaceAllBtn')) $('cueReplaceAllBtn').onclick=act(()=>{
        if(!project?.cues?.length)throw Error(T('Add or transcribe captions first.'));
        const findVal=String($('cueFindInput')?.value||'');
        if(!findVal)throw Error(T('Enter text to find.'));
        const repVal=String($('cueReplaceInput')?.value??'');
        let hits=0;
        const updated=copy(project.cues);
        updated.forEach(c=>{
            if(!c.text.includes(findVal))return;
            const nextText=c.text.split(findVal).join(repVal).replace(/\s+/g,' ').trim();
            if(!nextText||nextText===c.text)return;
            hits++;
            c.text=nextText;
            if(Array.isArray(c.words)&&c.words.length)c.words=[];
        });
        if(hits){
            CaptionTiming.validate(updated,project.duration);
            edit(()=>{project.cues=updated;});
        }
        say(hits?Tn(hits,'Replaced in {count} line.','Replaced in {count} lines.'):T('No matching caption text found.'));
    });
    for(const [id,maxWords] of [['chunk1w',2],['chunk3w',3],['chunk5w',5]]){
        const btn=$(id);
        if(btn) btn.onclick=act(()=>{
            if(!project?.cues?.length)throw Error(T('Add or transcribe captions first.'));
            let seq=0;
            const next=CaptionTiming.chunkCues(project.cues,maxWords,()=>'cue_'+Date.now().toString(36)+'_'+Math.random().toString(36).slice(2,6)+'_'+(++seq));
            CaptionTiming.validate(next,project.duration);
            edit(()=>{
                project.cues=next;
                selected=project.cues.length?Math.min(Math.max(0,selected),project.cues.length-1):-1;
            });
            say(Tn(project.cues.length,'You now have {count} line.','You now have {count} lines.'));
        });
    }
    if($('closeGapsBtn')) $('closeGapsBtn').onclick=act(()=>{
        if(!project?.cues?.length)throw Error(T('Add or transcribe captions first.'));
        const next=CaptionTiming.closeGapsAndFixOverlaps(project.cues,project.duration,0.35);
        CaptionTiming.validate(next,project.duration);
        edit(()=>{project.cues=next;});
        say(T('Small gaps closed.'));
    });
    for(const [id,mode] of [['caseUpperBtn','upper'],['caseTitleBtn','title'],['caseLowerBtn','lower'],['stripPunctBtn','strip_punct']]){
        const btn=$(id);
        if(btn) btn.onclick=act(()=>{
            if(!project?.cues?.length)throw Error(T('Add or transcribe captions first.'));
            const next=CaptionTiming.transformCuesText(project.cues,mode);
            CaptionTiming.validate(next,project.duration);
            edit(()=>{project.cues=next;});
        });
    }
    function undo(redo=false) {
        if(drawing.undo(redo)) return;  // the last stroke, while someone draws
        if(project) undoPresses.press(redo);
    }
    function takeStep(redo) {
        const source=redo?future:history,dest=redo?history:future;if(!project||!source.length)return;
        const step=source.pop(),kind=undoKinds[step.kind];
        if(kind){say('');dest.push({kind:step.kind,state:kind.read()});kind.restore(step.state);return;}
        dest.push(snapshot());Object.assign(project,step);selected=Math.min(selected,project.cues.length-1);changed();refresh();
    }
    $('undo').onclick=()=>undo();$('redo').onclick=()=>undo(true);
    function saveLyricsDraft() {
        if(project) storeDraft('lyrics', {text:$('lyrics').value, language:$('alignLanguage').value, start:$('alignStart').value, end:$('alignEnd').value});
    }
    $('lyrics').oninput=saveLyricsDraft;
    $('alignLanguage').onchange=saveLyricsDraft;
    $('alignStart').onchange=saveLyricsDraft;
    $('alignEnd').onchange=saveLyricsDraft;
    $('clearLyricsDraft').onclick=()=>{if(project)storeDraft('lyrics',null);$('lyrics').value='';};
    $('paste').onclick=()=>{
        if(!project)return;
        $('alignStart').value=0;
        $('alignEnd').value=project.duration.toFixed(3);
        $('alignLanguage').value=$('language').value||'auto';
        const draft=readDraft('lyrics');
        if(draft&&draft.text) {
            $('lyrics').value=draft.text;
            if(draft.language)$('alignLanguage').value=draft.language;
            if(draft.start!==undefined)$('alignStart').value=draft.start;
            if(draft.end!==undefined)$('alignEnd').value=draft.end;
        }
        // Lyrics for a song that has captions already are there to correct them, so that is the one button.
        // Without captions the app has to listen first.
        const timed=project.cues.length>0;
        $('lyricsTitle').textContent=timed?T('Paste the right lyrics'):T('Paste your lyrics');
        $('correctLyrics').classList.toggle('primary',timed);$('alignLyrics').classList.toggle('primary',!timed);
        $(timed?'lyricsOtherWay':'lyricsActions').append($('alignLyrics'));
        $('alignLyrics').textContent=timed?T('Listen again and match'):T('Match to the singing');
        $('lyricsHint').hidden=!timed;
        $('lyricsDialog').showModal();
    };
    $('fixWithLyrics').onclick=$('lyricsMenu').onclick=()=>$('paste').onclick();
    $('useCurrentLyrics').onclick=()=>{
        $('lyrics').value=project.cues.map(c=>c.text).join('\n');
        saveLyricsDraft();
    };
    $('correctLyrics').onclick=act(async()=>{
        if(!$('lyrics').value.trim())throw Error(T('Paste your correct lyrics first.'));
        if(!project.cues?.length)throw Error(T('Transcribe the audio or import subtitles first so we have line timings to match.'));
        const options={text:$('lyrics').value,language:$('alignLanguage').value,start:Number($('alignStart').value),end:Number($('alignEnd').value)};
        $('correctLyrics').disabled=true;
        try {checkpoint();translateRest=hasTranslations();await job('correct-lyrics',options);$('lyricsDialog').close();}
        finally {$('correctLyrics').disabled=false;}
    });
    $('alignLyrics').onclick=act(async()=>{
        if(!$('lyrics').value.trim())throw Error(T('Paste the lyrics sung in this video first.'));
        const options={text:$('lyrics').value,language:$('alignLanguage').value,start:Number($('alignStart').value),end:Number($('alignEnd').value),review:true};
        $('alignLyrics').disabled=true;
        try {checkpoint();translateRest=hasTranslations();await job('align',{...options,sections:true});$('lyricsDialog').close();} finally {$('alignLyrics').disabled=false;}
    });
    $('resumeLyrics').onclick=act(async()=>{
        if(!$('lyrics').value.trim())throw Error(T('Restore the same pasted lyrics, language and range before resuming.'));
        await job('align',{text:$('lyrics').value,language:$('alignLanguage').value,
            start:Number($('alignStart').value),end:Number($('alignEnd').value),review:true,sections:true,resume:true});
        $('lyricsDialog').close();
    });
    let lyricListenEnd=null;
    video.addEventListener('timeupdate',()=>{
        if(lyricListenEnd!==null && video.currentTime>=lyricListenEnd){video.pause();lyricListenEnd=null;}
    });
    $('lyricReviewDialog').addEventListener('close',()=>{video.pause();lyricListenEnd=null;});
    function showLyricReview() {
        const proposal=project?.lyric_proposal;
        if(!proposal)return;
        const rows=$('lyricReviewRows');rows.replaceChildren();
        const cues=proposal.cues.filter(c=>c.start>=proposal.start && c.end<=proposal.end);
        const flagged=cues.filter(needsReview).length;
        $('lyricReviewSummary').textContent=T('Proposed lines: {lines} · To check: {flagged}. Your saved captions are unchanged. Listen to the song and compare the text below. Timing labels are checks, not accuracy scores.',{lines:cues.length,flagged});
        for(const cue of cues) {
            const card=document.createElement('article');card.className='lyricReviewRow';
            const timing=document.createElement('button');timing.type='button';
            timing.textContent=T('Listen {start}–{end} s',{start:cue.start.toFixed(2),end:cue.end.toFixed(2)});
            timing.onclick=act(async()=>{$('loop').checked=false;lyricListenEnd=cue.end;video.currentTime=cue.start;await startVideo();});
            const label=document.createElement('strong');label.textContent=needsReview(cue)?T('Check timing'):T('Word timings available');
            const old=document.createElement('p');
            old.textContent=T('Now: {text}',{text:project.cues.filter(c=>c.start<cue.end && c.end>cue.start).map(c=>c.text).join(' / ')||T('(No caption here)')});
            const next=document.createElement('p');next.textContent=T('Proposed: {text}',{text:cue.text});
            const note=document.createElement('small');note.textContent=translateMessage(cue.karaoke?.note)||T('Review while listening, especially sustained notes and repeated choruses.');
            card.append(timing,label,old,next,note);rows.append(card);
        }
        $('lyricReviewDialog').showModal();
    }
    $('reviewLyrics').onclick=showLyricReview;
    $('closeLyricReview').onclick=()=>{video.pause();$('lyricReviewDialog').close();};
    async function finishLyricReview(action) {
        video.pause();await save();
        const proposal=project.lyric_proposal;if(!proposal)return;
        if(action==='apply')checkpoint();
        project=await api(`/api/captions/${project.id}/lyric-proposal`,'POST',
            {revision:project.revision,id:proposal.id,action});
        $('lyricReviewDialog').close();selected=0;refresh();
        const rest=translateRest&&action==='apply';translateRest=false;
        if(rest)await translateTheRest();
    }
    $('applyLyricReview').onclick=act(()=>finishLyricReview('apply'));
    $('discardLyricReview').onclick=act(()=>finishLyricReview('discard'));
    for(const id of ['translationNotes','translationGlossary','translationModel'])$(id).onchange=()=>{
        if(project)edit(()=>{project.translation_settings={notes:$('translationNotes').value,glossary:$('translationGlossary').value,model:$('translationModel').value};},false);secondAsked='';
    };
    /** 'ko' for a song that is mostly in Korean: another translator is the best one for it. */
    const sungIn=()=>{const lines=project?.cues||[];return lines.length&&lines.filter(cue=>/[\uac00-\ud7a3]/.test(cue.text)).length*2>lines.length?'ko':'';};
    let translators=null;
    /** Name the translator next to the Translate button, and list the others with what is different about each. */
    function showTranslators() {
        if(!translators) return;
        const {models,auto}=translators,picked=$('translationModel').value,chosen=models.find(m=>m.name===picked);
        const name=chosen?.title||picked||(auto.available?auto.title||auto.model:'');
        $('translatorChip').textContent=name?T('Translator: {name}',{name}):T('No translator installed yet');
        if(!window.modelChoices) return;
        const best={value:'',title:T('Choose for me'),note:auto.available?auto.title||auto.model:'',
            about:auto.available?T('Not sure? Keep this. The app takes the best one for this PC and for the language.'):T('No translator installed yet')};
        $('translatorChoices').replaceChildren(window.modelChoices([best,...window.suggestedFirst(models,project?.style?.translation_language||'en',sungIn())],picked,T('Translator on this PC'),value=>{
            $('translationModel').value=value;$('translationModel').onchange();showTranslators();
        }));
        $('translatorNote').textContent=window.suggestionsNote;
    }
    async function refreshTranslationModels(){
        if(translationModelsPending) return translationModelsPending;
        translationModelsPending=(async()=>{
            try{
                const lang=project?.style?.translation_language||'en';
                const data=await api(`/api/captions/translation-models?language=${lang}${project?.id?`&project=${project.id}`:''}`);
                translationModelsLoaded=translatorsFor();
                const currentVal=$('translationModel').value||(project?.translation_settings?.model||'');
                const auto=data.auto||{};
                translationSetup=data.setup||null;
                translators={models:data.models||[],auto};
                $('translationModel').replaceChildren(new Option('',''),...translators.models.map(m=>new Option(m.title,m.name)));
                if(currentVal&&translators.models.some(m=>m.name===currentVal))$('translationModel').value=currentVal;
                showTranslators();
                const size=translationSetup?.size_bytes?` (${(translationSetup.size_bytes/1e9).toFixed(1)} GB)`:'';
                $('setupTranslationModel').textContent=translationSetup?T('Set up {name}',{name:translationSetup.name+size}):T('Set up a translator');
                $('setupTranslationModel').hidden=Boolean(auto.available&&!translationSetup);
            }catch(e){say(e.message,true);}
            finally{translationModelsPending=null;}
        })();
        return translationModelsPending;
    }
    if($('findTranslationModels')) $('findTranslationModels').onclick=act(async()=>{await refreshTranslationModels();say('');});
    if($('setupTranslationModel')) $('setupTranslationModel').onclick=()=>{
        if(typeof window.openAISetup==='function')window.openAISetup(translationSetup?.item_id);
    };
    const translateJob=(ids=null,resume=false)=>job('translate',{language:project.style.translation_language||'en',ids,resume});
    const hasTranslations=()=>Boolean(project?.cues.some(c=>c.translations?.[lineLanguage()]?.text));
    /** New lyrics in a song that was translated: the lines with new words get their translation too. */
    async function translateTheRest() {
        const lang=lineLanguage();
        const ids=project.cues.filter(c=>{const entry=c.translations?.[lang];return !entry?.locked&&(!entry?.text||entry.status==='stale');}).map(c=>c.id);
        if(!ids.length||translators?.auto.available===false)return;
        await translateJob(ids);sayAfter=T('Your lyrics are in, and the new lines are translated.');oneStep=true;  // one Undo takes back the lyrics and their translations
    }
    /** Translating one line on request replaces it even if it was typed by hand. */
    async function translateLine() {
        const c=current();if(!c)throw Error(T('Click a line first.'));
        const entry=c.translations?.[project.style.translation_language||'en'];
        if(entry?.locked) edit(()=>{entry.locked=false;},false);
        await translateJob([c.id]);
    }
    $('translateAll').onclick=act(async()=>{
        if(!project?.cues.length)throw Error(T('Add captions first, then translate them.'));
        await translateJob();
    });
    $('translateSelected').onclick=act(translateLine);
    $('resumeTranslation').onclick=act(async()=>{$('translationPanel').close();await translateJob(null,true);});
    $('closeTranslationPanel').onclick=()=>$('translationPanel').close();
    /** Put a finished translation under its lines. Lines the translator was unsure about stay marked until kept. */
    async function applyTranslations() {
        const proposal=project?.translation_proposal;if(!proposal)return;
        const lines=copy(proposal.lines);
        // Translations someone typed or kept by hand are locked, and the server leaves those alone.
        const open=Object.keys(lines).filter(id=>!project.cues.find(c=>c.id===id)?.translations?.[proposal.language]?.locked);
        let unsure=0;
        for(const id of open) if(lines[id].note&&lines[id].route!=='same'){lines[id].status='review';unsure++;}
        const alone=!oneStep;oneStep=false;
        if(alone)checkpoint(false);
        try {
            project=await api(`/api/captions/${project.id}/translation-proposal`,'POST',{id:proposal.id,revision:project.revision,action:'apply',lines});
        } catch(e) {
            if(e.status!==409)throw e;
            if(alone)history.pop();
            project=await api(`/api/captions/${project.id}/translation-proposal`,'POST',{id:proposal.id,revision:project.revision,action:'discard'});
            refresh();say(T('Your captions changed while they were being translated. Press Translate again.'),true);return;
        }
        if(project.style.track_mode==='original'){project.style.track_mode='both';dirty=true;generation++;await save();}
        refresh();
        const same=open.filter(id=>lines[id].route==='same').length,total=open.length-same,kept=Object.keys(lines).length-open.length;
        checkNext=total>1&&Boolean($('autoCheck').checked);
        if(!total&&!kept&&same) {say(Tn(same,'This line is already in {language}, so it needs no translation.','These lines are already in {language}, so they need no translation.',{language:languageName(proposal.language)}));return;}
        say([Tn(total,'{count} line translated.','{count} lines translated.'),same&&T('Already in {language}: {count}.',{language:languageName(proposal.language),count:same}),
            unsure&&T('Marked to check: {count}.',{count:unsure}),kept&&T('Kept because you wrote them yourself: {count}.',{count:kept})].filter(Boolean).join(' '));
    }
    /* The second check: another model reads the translation, and each of its suggestions waits for a choice. */
    let checkModel='',checkAsked='',checkRunning=false,checkNext=false;
    const taken=new Set();let takenOf='';  // what was picked, and in which check: closing the window keeps it
    const lineLanguage=()=>project?.style?.translation_language||'en';
    /** Lines with a translation the app wrote. A line somebody wrote or picked is locked and stays out of it. */
    const canCheck=()=>Boolean(checkModel&&project?.cues.some(c=>{
        const entry=c.translations?.[lineLanguage()];
        return entry?.text&&!entry.locked&&entry.status!=='stale'&&!CaptionTiming.sameWords(entry.text,c.text);
    }));
    const openFixes=()=>(project?.translation_check?.fixes||[]).map((fix,number)=>({...fix,number})).filter(fix=>fix.ids.some(id=>{
        const c=project.cues.find(x=>x.id===id);
        return c?.text===fix.source&&(c.translations?.[project.translation_check.language]?.text||'').trim()===fix.now;
    }));
    async function findCheckModel() {
        const id=project.id,lang=lineLanguage(),asked=JSON.stringify([id,lang,project.translation_settings?.model||'']);
        if(checkAsked===asked)return;
        checkAsked=asked;checkModel='';
        const {model,helps}=await api(`/api/captions/${id}/translation-check?language=${lang}`).catch(()=>({}));
        if(checkAsked!==asked)return;
        let chosen=null;try{chosen=localStorage.getItem('checkTranslations');}catch{}
        $('autoCheck').checked=chosen?chosen==='on':Boolean(helps);  // by itself only where it was worth the wait
        checkModel=model||'';$('autoCheckRow').hidden=!checkModel;drawCheckButton();
    }
    function drawCheckButton() {
        if(!project)return;
        findCheckModel();
        const waiting=project.translation_check?openFixes().length:0;
        $('checkTranslation').hidden=!waiting&&!canCheck();
        $('checkTranslation').textContent=waiting?Tn(waiting,'See {count} suggested fix','See {count} suggested fixes'):T('Check with {model}',{model:checkModel});
    }
    async function checkJob() {await job('translation-check',{language:lineLanguage()});checkRunning=true;}
    $('checkTranslation').onclick=act(async()=>{
        if(project.translation_check&&openFixes().length) {showCheck();return;}
        await checkJob();
    });
    const MISTAKES={wrong_meaning:T('Wrong meaning'),wrong_word:T('Wrong word'),grammar:T('Grammar'),missing:T('Something is missing or added'),unnatural:T('Sounds unnatural')};
    function showCheck() {
        const fixes=openFixes(),rows=$('checkRows');rows.replaceChildren();
        if(takenOf!==project.translation_check.id) {taken.clear();takenOf=project.translation_check.id;}
        for(const number of taken) if(!fixes.some(fix=>fix.number===number)) taken.delete(number);
        $('checkSummary').textContent=[T('{model} looked at the translation of {count} different lines.',{model:project.translation_check.model,count:project.translation_check.checked}),
            T('Its suggestions can be wrong too, so take only what you like better.')].join(' ');
        for(const fix of fixes) {
            const row=document.createElement('article');
            const part=(tag,name,text,mark)=>{const node=document.createElement(tag);node.className=name;node.textContent=text;if(mark)node.setAttribute('data-mark',mark);return node;};
            const choice=document.createElement('div');choice.className='seg';
            const keep=document.createElement('button'),take=document.createElement('button');
            keep.type=take.type='button';keep.textContent=T('Keep mine');take.textContent=T('Take it');
            const draw=()=>{const on=taken.has(fix.number);row.className='checkRow'+(on?' taken':'');keep.className=on?'':'active';take.className=on?'active':'';keep.setAttribute('aria-pressed',String(!on));take.setAttribute('aria-pressed',String(on));};
            const pick=on=>{if(on)taken.add(fix.number);else taken.delete(fix.number);draw();drawCheckDone();};
            keep.onclick=()=>pick(false);take.onclick=()=>pick(true);row.pick=pick;
            choice.append(keep,take);
            const why=[MISTAKES[fix.mistake],(document.documentElement.lang||'en')==='en'&&fix.reason].filter(Boolean).join(': ');
            row.append(part('p','source',fix.source+(fix.ids.length>1?` (×${fix.ids.length})`:'')),part('p','now',fix.now,T('Now:')),part('p','new',fix.text,T('Suggested:')),part('small','why',why),choice);
            draw();rows.append(row);
        }
        drawCheckDone();$('checkDialog').showModal();
    }
    function drawCheckDone() {$('checkDone').textContent=taken.size?Tn(taken.size,'Change {count} line','Change {count} lines'):T('Keep everything as it is');}
    $('checkAll').onclick=()=>{for(const row of $('checkRows').children)row.pick(true);};
    $('checkNone').onclick=()=>{for(const row of $('checkRows').children)row.pick(false);};
    $('checkLater').onclick=()=>$('checkDialog').close();
    $('checkDone').onclick=act(async()=>{
        await save();
        if(taken.size)checkpoint();
        const count=taken.size;
        project=await api(`/api/captions/${project.id}/translation-check/finish`,'POST',{id:project.translation_check.id,revision:project.revision,accept:[...taken]});
        $('checkDialog').close();refresh();
        say(count?Tn(count,'{count} suggestion used. Undo brings the old line back.','{count} suggestions used. Undo brings the old lines back.'):T('Your translation stays as it was.'));
    });
    $('autoCheck').onchange=()=>{try{localStorage.setItem('checkTranslations',$('autoCheck').checked?'on':'off');}catch{}};
    document.querySelectorAll('[data-track]').forEach(b=>{b.onclick=()=>{$('track_mode').value=b.dataset.track;$('track_mode').onchange();};});
    async function downloadCaptionFile(path, filename) {
        await save();
        const response = await fetch(`/api/captions/${project.id}/${path}`);
        if (!response.ok) {
            const error = await response.json().catch(() => ({}));
            throw Error(translateMessage(error.error) || T('Could not export captions. Please try again.'));
        }
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement('a');
        link.href = url; link.download = filename;
        document.body.append(link); link.click(); link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
    }
    /* Export guard: nothing is silently dropped from a bilingual or translation export. */
    let exportGuardResolve=null;
    function closeExportGuard(choice){
        const resolve=exportGuardResolve;exportGuardResolve=null;
        if($('exportGuardDialog')?.open)$('exportGuardDialog').close();
        resolve?.(choice);
    }
    async function exportGuard(mode) {
        if(!project||mode==='original')return {proceed:true,skip:false};
        await save();
        const language=project.style.translation_language||'en';
        const report=await api(`/api/captions/${project.id}/translation-status?language=${encodeURIComponent(language)}`);
        const pending=[...report.review,...report.stale],missing=report.missing;
        if(!pending.length&&!missing.length)return {proceed:true,skip:false};
        const total=pending.length+missing.length;
        $('exportGuardTitle').textContent=pending.length?Tn(total,'{count} line to check first','{count} lines to check first'):Tn(total,'{count} line has no translation','{count} lines have no translation');
        $('exportGuardKeep').hidden=!pending.length;$('exportGuardSkip').textContent=pending.length?T('Export without them'):T('Export anyway');
        $('exportGuardSkip').classList.toggle('primary',!pending.length);$('exportGuardReview').textContent=pending.length?T('Check them'):T('Add it now');
        const parts=[];
        if(pending.length)parts.push(Tn(pending.length,'{count} translation may not match the line.','{count} translations may not match the line.'));
        if(missing.length&&pending.length)parts.push(Tn(missing.length,'{count} line has no translation yet.','{count} lines have no translation yet.'));
        parts.push(mode==='translation'?T('These lines will be left out of the export.'):T('These lines will show only the original text.'));
        $('exportGuardSummary').textContent=parts.join(' ');
        const rows=$('exportGuardRows');rows.replaceChildren();
        for(const item of [...pending,...missing].sort((a,b)=>a.index-b.index).slice(0,8)){
            const li=document.createElement('li');
            const badge=document.createElement('span');badge.className='trBadge '+(item.status||'missing');
            badge.textContent=NEEDS[{missing:'missing',stale:'old'}[item.status]||'unsure'][0];
            const label=document.createElement('span');label.textContent=`#${item.index+1} ${item.text}${item.translation?' → '+item.translation:''}`;
            li.append(badge,label);rows.append(li);
        }
        if(total>8){const more=document.createElement('li');more.className='hint';more.textContent=T('…and {count} more.',{count:total-8});rows.append(more);}
        $('exportGuardKeep').disabled=!pending.length;
        const choice=await new Promise(resolve=>{exportGuardResolve=resolve;$('exportGuardDialog').showModal();});
        if(choice==='keep'){
            checkpoint();
            for(const item of pending){
                const cue=project.cues.find(c=>c.id===item.id),entry=cue?.translations?.[language];
                if(entry?.text)await CaptionTiming.setCueTranslation(cue,language,entry.text,{status:'approved',note:''});
            }
            changed();await save();
            say(Tn(pending.length,'{count} translation kept and approved.','{count} translations kept and approved.'));
            return {proceed:true,skip:missing.length>0};
        }
        if(choice==='review'){
            const first=[...pending,...missing].sort((a,b)=>a.index-b.index)[0];
            const index=project.cues.findIndex(c=>c.id===first?.id);
            if(index>=0){select(index);toolbar.open('captions');$('sideTranslationText')?.focus?.();}
            return {proceed:false};
        }
        return choice==='skip'?{proceed:true,skip:true}:{proceed:false};
    }
    if($('exportGuardKeep')){
        $('exportGuardKeep').onclick=()=>closeExportGuard('keep');
        $('exportGuardReview').onclick=()=>closeExportGuard('review');
        $('exportGuardSkip').onclick=()=>closeExportGuard('skip');
        $('exportGuardCancel').onclick=()=>closeExportGuard('cancel');
        $('exportGuardDialog').addEventListener('close',()=>closeExportGuard('cancel'));
    }
    async function guardedCaptionFile(mode,path,filename){
        const guard=await exportGuard(mode);
        if(!guard.proceed)return;
        const separator=path.includes('?')?'&':'?';
        await downloadCaptionFile(guard.skip?`${path}${separator}skip_missing=1`:path,filename);
    }
    $('translationSrt').onclick=act(()=>guardedCaptionFile('translation',`srt?mode=translation&language=${project.style.translation_language||'en'}`, 'translation.srt'));
    $('bilingualSrt').onclick=act(()=>guardedCaptionFile('both',`srt?mode=both&language=${project.style.translation_language||'en'}`, 'bilingual.srt'));
    $('styledAss').onclick=act(()=>guardedCaptionFile(project.style.track_mode||'original','ass', 'captions.ass'));
    $('cancelLyrics').onclick=()=>$('lyricsDialog').close();
    $('applyLyrics').onclick=act(()=>{
        const lines=$('lyrics').value.split(/\r?\n/).map(l=>l.trim()).filter(Boolean);
        if(!lines.length||lines.length>5000)throw Error(T('Paste between 1 and 5,000 lines.'));
        if(project.cues.length&&!confirm(T('Replace existing captions with these lyrics? You can undo this.')))return;
        edit(()=>{project.cues=lines.map((text,i)=>({text,start:project.duration*i/lines.length,end:project.duration*(i+1)/lines.length,words:[]}));project.timing='estimated';selected=0;});
        $('lyricsDialog').close();$('getCaptions').hidden=true;$('timingNote').textContent=T('Evenly spaced lyric estimates — drag each line to match the vocals. These have not been aligned to the audio.');
    });
    $('subtitleFile').onchange=act(async()=>{
        const file=$('subtitleFile').files[0];if(!file||!project)return;
        if(file.size>2000000)throw Error(T('Use a subtitle file smaller than 2 MB.'));
        const data=await api(`/api/captions/${project.id}/import`,'POST',{text:await file.text()});
        if(project.cues.length&&!confirm(T('Replace existing captions with this file? You can undo this.')))return;
        edit(()=>{project.cues=data.cues;project.timing='imported';selected=0;});$('getCaptions').hidden=true;$('subtitleFile').value='';
        if(data.left_out) say(Tn(data.left_out,'{count} line starts after the end of the video, so it was left out.','{count} lines start after the end of the video, so they were left out.'));
    });
    async function job(kind,options) {
        if(!project)return;
        if(sending) await sending;
        if(compositionPending()) await applyChanges();
        await save();
        project=await api(`/api/captions/${project.id}/${kind}`,'POST',{...options,revision:project.revision});
        pendingPreview=kind==='render' && options.preview;pendingExport=kind==='render' && !options.preview;
        setBusy(true);say(project.status);poll();
    }
    function needsReview(c){return !c.words?.length || ['review','estimated','edited'].includes(c.karaoke?.state);}
    function drawKaraokeSummary() {
        if(!project)return;
        const total=project.cues.length, missing=project.cues.filter(c=>!c.words?.length).length;
        const wants=Boolean(project.style.karaoke||project.style.cumulative||project.style.word_pop||project.style.word_box);
        $('karaokeHelp').hidden=!(wants&&missing&&total);
        $('karaokeSummary').textContent=missing===total?T('The app needs to find when each word is sung.'):Tn(missing,'{count} line has no word timing yet.','{count} lines have no word timing yet.');
        $('restoreKaraoke').disabled=busy||!project.karaoke_backup;
    }
    async function addKaraoke(index, extra={}) {
        if(!project?.cues.length)throw Error(T('Import subtitles or add lines first.'));
        video.pause();checkpoint();await job('karaoke',{language:$('karaokeLanguage').value,index,...extra});
    }
    $('estimateMissing').onclick=act(()=>{if(!project||!confirm(T('Use evenly spaced estimates for all lines still missing word timings? These are not matched to the audio.')))return;timingEdit(()=>project.cues.filter(c=>!c.words?.length).forEach(c=>{const words=c.text.trim().split(/\s+/);c.words=words.map((text,i)=>({text,start:i===0?c.start:c.start+(c.end-c.start)*i/words.length,end:i===words.length-1?c.end:c.start+(c.end-c.start)*(i+1)/words.length}));c.karaoke={state:'estimated',note:'Evenly spaced estimates, not audio alignment'};}));});
    $('karaokeAll').onclick=act(()=>addKaraoke());
    $('karaokeReview').onclick=act(()=>addKaraoke(undefined,{only_review:true}));
    $('karaokeResume').onclick=act(()=>addKaraoke(undefined,{resume:true}));
    $('karaokeLine').onclick=act(()=>{if(current())return addKaraoke(selected);});
    $('nextReview').onclick=()=>{if(!project)return;for(let n=1;n<=project.cues.length;n++){const i=(Math.max(-1,selected)+n)%project.cues.length;if(needsReview(project.cues[i])){select(i);return;}}say(T('No lines are flagged. You can still review any line while listening.'));};
    $('markReviewed').onclick=act(()=>{if(!current()?.words?.length)throw Error(T('Add word timings before marking this line reviewed.'));edit(()=>{current().karaoke={...current().karaoke,state:'checked',note:'Reviewed manually'};});});
    $('restoreKaraoke').onclick=act(async()=>{if(!project||!confirm(T('Restore captions from before the last karaoke operation? Current caption edits will be replaced; your video and style are kept.')))return;await save();checkpoint();project=await api(`/api/captions/${project.id}/restore-karaoke`,'POST',{revision:project.revision});selected=0;refresh();});
    /** The captions are made. The first words of a song can come late, so go to them instead of leaving the picture empty. */
    function showFirstLine() {
        select(0);
        sayAfter=Tn(project.cues.length,'{count} line is ready. Press Play to watch it.','{count} lines are ready. Press Play to watch them.');
    }
    /** Subtitles that the creator uploaded with a YouTube video. The start panel offers them next to listening. */
    let ownLines=null;
    async function offerOwnSubtitles() {
        const pid=project?.id;ownLines=null;$('ownSubtitles').hidden=true;
        if(!project?.origin_path) return;
        const found=await api(`/api/captions/${pid}/own-subtitles`);
        if(project?.id!==pid||!found.language) return;
        ownLines=found;
        $('ownSubtitlesText').textContent=T('This video has subtitles from its creator, in {language}.',{language:translateMessage(found.name)});
        $('ownSubtitles').hidden=false;
    }
    $('useOwnSubtitles').onclick=act(async()=>{
        if(!ownLines||!project||busy) return;
        if(project.cues.length&&!confirm(T('Replace existing captions with these subtitles? You can undo this.'))) return;
        const {cues,language}=ownLines;
        edit(()=>{project.cues=copy(cues);project.timing='imported';selected=0;});
        $('getCaptions').hidden=true;
        if([...$('language').options].some(option=>option.value===language)) $('language').value=language;
        showFirstLine();const ready=sayAfter;sayAfter='';refresh();say(ready);
        const next=$('translateAfter').value;
        if(next&&next!==language) {$('translation_language').value=next;$('translation_language').onchange?.();await translateJob();}
    });
    $('transcribe').onclick=act(async()=>{
        if(project?.cues.length&&!confirm(T('Replace existing captions with automatic transcription? The current version stays saved if transcription fails.')))return;
        checkpoint();await job('transcribe',{language:$('language').value});
        listened=true;
        translateNext=$('translateAfter').value;
    });
    /** The export shows what the preview shows, so a change that is still on its way goes in first. */
    async function finishChanges() {
        await drawing.finish(true);
        if(sending) await sending;
        if(compositionPending()&&!applying) await applyChanges();
        if(applying||busy||compositionPending()) throw Error(T('Your last change is still being put in the video. Try again in a moment.'));
    }
    // A 5-second check is not an export: it renders approved translations only and never blocks on review.
    /** Make five seconds from the red line on, exactly as the export makes them, and play them. */
    async function playExactly() {
        if(!project||busy) return;
        await finishChanges();$('exportDialog').close();video.pause();
        await job('render',{preview:true,quality:$('renderQuality').value||'standard',force_cpu:$('renderCpu').checked,skip_unapproved:true,start:Math.max(0,Math.min(video.currentTime,project.duration-5))});
    }
    $('renderCheck').onclick=act(playExactly);
    document.querySelectorAll('[data-exact]').forEach(button=>{button.onclick=act(playExactly);});
    $('export').onclick=act(async()=>{
        await finishChanges();
        $('exportDialog').close?.();
        const guard=await exportGuard(project.style.track_mode||'original');if(!guard.proceed)return;
        return job('render',{preview:false,quality:$('renderQuality').value||'standard',force_cpu:$('renderCpu').checked,skip_unapproved:guard.skip});
    });
    $('srt').onclick=act(async()=>{await save();const a=document.createElement('a');a.href=`/api/captions/${project.id}/srt`;a.click();});
    $('stop').onclick=act(async()=>{
        if(!project)return;
        if(project.state!=='busy'){say(T('Nothing is running for this project.'));return;}
        if(!confirm(T('Stop the current task for this project? Saved captions are kept; other app jobs keep running.')))return;
        const d=await api(`/api/captions/${project.id}/cancel`,'POST',{});
        say(d.status||T('Stopping…'));
        if(d.cancelled)poll();
    });
    $('closeRender').onclick=()=>$('renderDialog').close();
    $('renderDialog').addEventListener('close',()=>$('renderVideo').pause());
    window.addEventListener('resize',()=>{fitVideo();drawTimeline();});
    if(typeof ResizeObserver !== 'undefined') {
        const centerEl = document.querySelector('.stageWrap');
        if(centerEl) {
            new ResizeObserver(()=>{fitVideo();drawTimeline();}).observe(centerEl);
        }
    }
    window.hasUnsavedChanges=()=>dirty;
    window.currentPlace=()=>project?.id?`/captions?project=${encodeURIComponent(project.id)}`:'/captions';
    window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
    /** Whether keys belong to this element because it holds words or numbers that are typed. */
    const typesWords=element=>element?.tagName==='TEXTAREA'||Boolean(element?.isContentEditable)
        ||(element?.tagName==='INPUT'&&!/^(range|checkbox|radio)$/.test(element.type));
    /** The keys that mean the selected layers while the Layers panel is open. True when one of them was used. */
    function layerKey(e,withCtrl) {
        const key=e.key.toLowerCase();
        if(withCtrl) {
            if(key==='b') layerEditor.split();
            else if(key==='d') layerEditor.duplicate();
            else return key==='a'&&layerEditor.selectAll();
            return true;
        }
        if(e.altKey) return false;
        const step=e.shiftKey?5:.5, arrow={arrowleft:[-step,0],arrowright:[step,0],arrowup:[0,-step],arrowdown:[0,step]}[key];
        if(arrow) return layerEditor.nudge(...arrow);
        if(key==='k') return layerEditor.toggleMark();
        if(key==='s') layerEditor.split();
        else if(key==='[') layerEditor.trim('start');
        else if(key===']') layerEditor.trim('end');
        else return key==='escape'&&layerEditor.leave();
        return true;
    }
    // Ctrl+C and Ctrl+V outside a text box mean layers: a copied picture or file becomes one, and copied layers appear again.
    const clipboardIsOurs=e=>project?.duration&&!e.defaultPrevented&&!typesWords(document.activeElement)&&!document.querySelector('dialog[open]')
        &&!document.body.classList.contains('no-project');
    document.addEventListener('copy',e=>{
        if(clipboardIsOurs(e)&&activePane==='layer'&&!String(getSelection())&&layerEditor.takeCopy(e.clipboardData)) e.preventDefault();
    });
    document.addEventListener('paste',e=>{if(clipboardIsOurs(e)&&layerEditor.paste(e.clipboardData)) e.preventDefault();});
    // A file let go beside the preview would replace the whole page with that file.
    for(const kind of ['dragover','drop']) document.addEventListener(kind,e=>{
        if(e.defaultPrevented||e.target.type==='file'||![...e.dataTransfer?.types||[]].includes('Files')) return;
        e.preventDefault();e.dataTransfer.dropEffect='none';
    });
    document.addEventListener('keydown',e=>{
        if(document.querySelector('dialog[open]')) {
            if(e.key === 'Escape') {
                const openModal = document.querySelector('dialog[open]');
                if(openModal) openModal.close?.();
            }
            return;
        }
        if(e.key==='Escape'&&document.body.classList.contains('previewAlone')) {e.preventDefault();$('fullScreen').click();return;}
        const menu=e.key==='Escape'&&document.querySelector('details.menu[open]');
        if(menu) {e.preventDefault();menu.open=false;menu.querySelector('summary').focus();return;}
        // In a box for words or numbers every key belongs to the box. A slider, a switch or a list only keeps the keys it uses:
        // undo still reaches the editor right after one of them was changed, and so does Delete for a layer.
        const withCtrl=(e.ctrlKey||e.metaKey)&&!e.altKey, onLayers=activePane==='layer';
        const forEditor=(withCtrl&&e.key.toLowerCase()==='z')||(onLayers&&(e.key==='Delete'||e.key==='Escape'||(withCtrl&&/^[abd]$/i.test(e.key))));
        if(typesWords(e.target)||(/INPUT|SELECT/.test(e.target.tagName)&&!forEditor)) return;
        if(!project||document.body.classList.contains('no-project'))return;
        if(e.key==='Escape'&&layerEditor.follow.picking()){e.preventDefault();layerEditor.follow.letGo();return;}
        if(e.key==='Escape'&&crop.picking()){e.preventDefault();crop.letGo();return;}
        if(e.key==='Escape'&&drawing.active()){e.preventDefault();toolbar.home();return;}
        if(onLayers&&!drawing.active()&&layerKey(e,withCtrl)){e.preventDefault();return;}
        if(e.code==='Space'){if(/BUTTON|SUMMARY/.test(e.target.tagName))e.target.blur();e.preventDefault();$('play').click();}
        if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z'){e.preventDefault();undo(e.shiftKey);}
        if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='b'){e.preventDefault();splitClipAtPlayhead();}
        if(e.key.toLowerCase()==='f'&&!e.ctrlKey&&!e.metaKey&&!e.altKey){e.preventDefault();$('fullScreen').click();}
        if(e.key==='['&&!e.ctrlKey&&!e.metaKey&&!e.altKey){e.preventDefault();$('setStart')?.click?.();}
        if(e.key===']'&&!e.ctrlKey&&!e.metaKey&&!e.altKey){e.preventDefault();$('setEnd')?.click?.();}
        if(e.key.toLowerCase()==='s'&&!e.ctrlKey&&!e.metaKey&&!e.altKey){e.preventDefault();$('split')?.click?.();}
        if(e.altKey&&(e.key==='ArrowUp'||e.key==='ArrowDown')){
            e.preventDefault();
            if(project?.cues?.length){
                const nextIdx=Math.max(0,Math.min(project.cues.length-1,(selected<0?0:selected)+(e.key==='ArrowUp'?-1:1)));
                select(nextIdx);
            }
        }
        if(e.key.toLowerCase()==='g'&&!e.ctrlKey&&!e.metaKey&&!e.altKey){
            e.preventDefault();
            const modes=['off','tiktok','shorts','frame'];
            const preset=$('safePreset');
            if(preset){
                const idx=modes.indexOf(preset.value);
                preset.value=modes[(idx+1)%modes.length];
                syncSafeGuides('select');
            }
        }
        if(e.key==='ArrowLeft'&&!e.altKey){
            e.preventDefault();
            const step = e.shiftKey ? 1.0 : 0.1;
            video.currentTime = Math.max(0, video.currentTime - step);
            drawTimeline();
        }
        if(e.key==='ArrowRight'&&!e.altKey){
            e.preventDefault();
            const step = e.shiftKey ? 1.0 : 0.1;
            video.currentTime = Math.min(video.duration || 0, video.currentTime + step);
            drawTimeline();
        }
        if(e.key==='Delete' || e.key==='Backspace'){
            e.preventDefault();
            deleteSelected();
        }
        if(e.key.toLowerCase()==='l' && !e.ctrlKey && !e.metaKey){
            e.preventDefault();
            const loopEl = $('loop');
            if(loopEl){loopEl.checked = !loopEl.checked; loopEl.dispatchEvent(new Event('change'));}
        }
    });
    
    if($('shortcutsBtn')) $('shortcutsBtn').onclick = () => {
        const d = $('shortcutsDialog');
        if(d) d.showModal?.();
    };
    if($('closeShortcuts')) $('closeShortcuts').onclick = () => {
        const d = $('shortcutsDialog');
        if(d) d.close?.();
    };
    $('exportCheckFaces').onclick=()=>{$('exportDialog').close();showPane('layer');layerEditor.follow.next(null);toolbar.open('follow');};
    $('openExport').onclick=()=>{
        const left=layerEditor.follow.unsure().length;
        $('exportFaces').hidden=!left;$('exportFacesText').textContent=left?Tn(left,'{count} moment of something you follow is not checked yet. If it hides a face, look at it before you share the video.','{count} moments of something you follow are not checked yet. If they hide a face, look at them before you share the video.'):'';
        $('exportDone').hidden=true;$('exportDialog').showModal();};
    $('closeExport').onclick=()=>$('exportDialog').close();
    $('showStart').onclick=act(showStart);
    $('openGetCaptions').onclick=()=>{$('getCaptions').hidden=!$('getCaptions').hidden;};
    $('closeGetCaptions').onclick=()=>{$('getCaptions').hidden=true;};
    // Split and Delete act on whatever is selected on the timeline.
    $('splitHere').onclick=()=>{if(activePane==='video'||activePane==='audio')splitClipAtPlayhead();else if(activePane==='layer')layerEditor.split();else $('split').click();};
    function deleteSelected() {
        if(!project||busy)return;
        if(activePane==='video') deleteClip();
        else if(activePane==='audio') {
            if(soundPicked==='main') say(T('The main sound stays with the video. To silence it, turn its volume down.'));
            else if(soundPicked==='music'&&!$('clearMusicBtn').hidden) $('clearMusicBtn').click();
        }
        else if(activePane==='layer') layerEditor.remove();
        else if(current()) $('delete').click();
    }
    $('deleteHere').onclick=deleteSelected;
    // Menus close after a choice or a click elsewhere.
    document.addEventListener('click',e=>{
        for(const menu of document.querySelectorAll('details.menu[open]')) {
            const inside=menu.contains(e.target);
            if(!inside||e.target.closest('.menuPanel button')) menu.open=false;
        }
    });
    // Drop a video on the start screen.
    const dropTarget=$('dropTarget');
    dropTarget.ondragover=e=>{e.preventDefault();dropTarget.classList.add('over');};
    dropTarget.ondragleave=()=>dropTarget.classList.remove('over');
    dropTarget.ondrop=act(async e=>{
        e.preventDefault();dropTarget.classList.remove('over');
        const file=e.dataTransfer?.files?.[0];if(!file||busy)return;
        const form=new FormData();form.append('video',file);await create(form);
    });
    /** Long songs open zoomed in enough to read the captions. */
    function fitZoom() {$('zoom').value=String(Math.max(1,Math.min(20,Math.round((project?.duration||0)/30))));}
    $('timelineScroll').onwheel=e=>{
        if(!project)return;
        const scroll=$('timelineScroll');
        if(e.ctrlKey||e.metaKey) {
            e.preventDefault();
            const x=e.clientX-scroll.getBoundingClientRect().left,at=(scroll.scrollLeft+x)/$('timeline').clientWidth;
            $('zoom').value=String(Math.max(1,Math.min(20,Number($('zoom').value)*(e.deltaY<0?1.2:1/1.2))));
            drawTimeline();scroll.scrollLeft=at*$('timeline').clientWidth-x;
        } else if(!e.shiftKey&&Math.abs(e.deltaY)>Math.abs(e.deltaX)) {e.preventDefault();scroll.scrollLeft+=e.deltaY;}
    };

    /** Zooming with the buttons or the slider keeps the red line in view. */
    function setZoom(value) {
        $('zoom').value=String(Math.max(1,Math.min(20,value)));drawTimeline();
        const scroll=$('timelineScroll');
        if(project?.duration) scroll.scrollLeft=video.currentTime/project.duration*$('timeline').clientWidth-scroll.clientWidth/2;
    }
    $('zoom').oninput=()=>setZoom(Number($('zoom').value));
    $('zoomOutBtn').onclick=()=>setZoom(Number($('zoom').value)/1.5);
    $('zoomInBtn').onclick=()=>setZoom(Number($('zoom').value)*1.5);
    $('zoomFitBtn').onclick=()=>setZoom(1);

    $('restoreNarrationBtn').onclick = act(async () => {
        if(!project?.narration_backup || !confirm(T('Restore the original audio and caption timings from before the AI voiceover?'))) return;
        await save();
        video.pause();
        project = await api(`/api/captions/${project.id}/restore-narration`, 'POST', {revision: project.revision});
        history=[];future=[];undoPresses.clear();selected=0;mountVideo();refresh();
    });

    async function checkRestart() {
        try {const health=await api('/api/health_check');$('restartNotice').hidden=!health.needs_restart;} catch {}
    }
    $('restartNow').onclick=act(async()=>{
        await save();
        say(T('Restarting local app engine…'));
        await api('/api/restart','POST',{});
        setTimeout(()=>location.reload(),2500);
    });
    checkRestart();setInterval(checkRestart,30000);

    setBusy(false);tick();
    (async()=>{
        await loadCustomFonts();
        const items = await listProjects().catch(() => []);
        const searchStr = typeof window !== 'undefined' && window.location ? window.location.search : '';
        const urlParams = (typeof URLSearchParams !== 'undefined' && searchStr) ? new URLSearchParams(searchStr) : null;
        const reqPid = urlParams?.get('project');
        const importPath = urlParams?.get('import');
        if(reqPid) {
            try { await load(reqPid); } catch (_) {}
        } else if (importPath) {
            try {
                const norm = importPath.replace(/\\/g, '/').toLowerCase();
                const existing = (Array.isArray(items) ? items : []).find(p => p.origin_path && p.origin_path.replace(/\\/g, '/').toLowerCase() === norm);
                if (existing) {
                    await load(existing.id);
                } else {
                    const f = new FormData();
                    f.append('path', importPath);
                    await create(f);
                }
                if (project?.id && typeof window !== 'undefined' && window.history?.replaceState) {
                    window.history.replaceState({}, '', `/captions?project=${encodeURIComponent(project.id)}`);
                }
            } catch (err) {
                say(err.message || T('Could not open that video in Captions Studio.'), true);
            }
        }
        await refreshLibraries();
    })().catch(e=>say(e.message,true));

})();
