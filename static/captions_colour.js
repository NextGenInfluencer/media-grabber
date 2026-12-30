/* The colours of the main video in the Captions Studio preview.

   Every colour change is one table: for each red, green and blue that goes in, the colour that comes out. The export reads such a
   table with FFmpeg; here the graphics card lays it over every picture that is shown. `apply` does the sums of `apply` in
   colour_table.py, and both are checked against tests/fixtures/colour_examples.json. */
const CaptionColour = (() => {
    'use strict';
    const SIZE = 33, SLIDERS = ['temperature', 'tint', 'highlights', 'shadows', 'whites', 'blacks', 'fade', 'clarity'];
    const BANDS = [0, 30, 60, 120, 180, 240, 285, 330], CURVES = ['all', 'red', 'green', 'blue'], WHEELS = ['low', 'middle', 'high'];
    const LIGHT = [0.2126, 0.7152, 0.0722], within = value => Math.max(0, Math.min(1, value));

    // ─── The sums ───

    /** The settings as the text that is kept: a fixed order, whole numbers, and nothing that stands at its middle. */
    function textOf(grade) {
        const kept = {}, moved = values => values.some(Boolean);
        for (const key of SLIDERS) if (Math.round(grade[key] || 0)) kept[key] = Math.round(grade[key]);
        if (grade.hsl && moved(grade.hsl.flat())) kept.hsl = grade.hsl;
        const curves = {}, wheels = {};
        for (const name of CURVES) if (grade.curves?.[name] && !straight(grade.curves[name])) curves[name] = grade.curves[name];
        for (const name of WHEELS) if (grade.wheels?.[name] && moved(grade.wheels[name])) wheels[name] = grade.wheels[name];
        if (Object.keys(curves).length) kept.curves = curves;
        if (Object.keys(wheels).length) kept.wheels = wheels;
        return Object.keys(kept).length ? JSON.stringify(kept) : '';
    }
    const straight = points => points.length === 2 && String(points) === '0,0,255,255';
    function parse(text) { try { return text ? JSON.parse(text) : {}; } catch { return {}; } }

    /** A smooth line through points between 0 and 255 that never swings past them, as a function between 0 and 1. */
    function curve(points) {
        const x = points.map(point => point[0] / 255), y = points.map(point => point[1] / 255), last = x.length - 1;
        const steps = x.slice(1).map((value, at) => value - x[at]), slopes = steps.map((step, at) => (y[at + 1] - y[at]) / step);
        const tangents = x.map((_, at) => {
            if (!at) return slopes[0];
            if (at === last) return slopes[last - 1];
            const before = slopes[at - 1], after = slopes[at], one = 2 * steps[at] + steps[at - 1], two = steps[at] + 2 * steps[at - 1];
            return before * after <= 0 ? 0 : (one + two) / (one / before + two / after);
        });
        return value => {
            const inside = Math.max(x[0], Math.min(x[last], value));
            let at = 0;
            while (at < last - 1 && inside >= x[at + 1]) at += 1;
            const share = (inside - x[at]) / steps[at], rest = 1 - share;
            return (1 + 2 * share) * rest ** 2 * y[at] + share * rest ** 2 * steps[at] * tangents[at]
                + share ** 2 * (3 - 2 * share) * y[at + 1] + share ** 2 * (share - 1) * steps[at] * tangents[at + 1];
        };
    }

    function bands([red, green, blue], hsl) {
        let most = Math.max(red, green, blue);
        const least = Math.min(red, green, blue), spread = most - least;
        if (!spread) return [red, green, blue];
        let hue = (most === red ? ((green - blue) / spread + 6) % 6 : most === green ? (blue - red) / spread + 2 : (red - green) / spread + 4) * 60 % 360;
        let strength = spread / most, turn = 0, stronger = 0, lighter = 0;
        BANDS.forEach((centre, number) => {
            const nearer = BANDS[(number + 7) % 8], further = BANDS[(number + 1) % 8], away = (hue - centre + 540) % 360 - 180;
            const weight = Math.max(0, 1 - Math.abs(away) / (away < 0 ? (centre - nearer + 360) % 360 : (further - centre + 360) % 360));
            turn += weight * hsl[number][0] * 0.3; stronger += weight * hsl[number][1] / 100; lighter += weight * hsl[number][2] / 100;
        });
        hue = (hue + turn + 360) % 360;
        most = within(most * (1 + 0.5 * lighter * strength));
        strength = within(strength * (1 + stronger));
        return [5, 3, 1].map(shift => { const k = (shift + hue / 60) % 6; return most - most * strength * within(Math.min(k, 4 - k)); });
    }

    /** A function that gives a colour between 0 and 1 as it looks with the settings. */
    function apply(grade) {
        const [warm, pink, highlights, shadows, whites, blacks, fade] = SLIDERS.map(key => (grade[key] || 0) / 100);
        const gains = [(1 + 0.25 * warm) * (1 + 0.06 * pink), 1 - 0.2 * pink, (1 - 0.25 * warm) * (1 + 0.06 * pink)];
        const lines = Object.fromEntries(Object.entries(grade.curves || {}).map(([name, points]) => [name, curve(points)]));
        const wheels = grade.wheels && WHEELS.map(name => (grade.wheels[name] || [0, 0, 0]).map(value => value / 100));
        return colour => {
            let out = colour.map((value, part) => value * gains[part]);
            const light = within(out[0] * LIGHT[0] + out[1] * LIGHT[1] + out[2] * LIGHT[2]), dark = 1 - light;
            const more = 0.8 * shadows * light * dark ** 3 + 0.8 * highlights * dark * light ** 3 + 0.2 * blacks * dark ** 4 + 0.2 * whites * light ** 4;
            out = out.map(value => within(value + more));
            if (wheels) out = out.map((value, part) => within(value + 0.4 * wheels[0][part] * (1 - value) ** 2 + 0.8 * wheels[1][part] * value * (1 - value) + 0.4 * wheels[2][part] * value ** 2));
            out = out.map((value, part) => lines[CURVES[part + 1]]?.(value) ?? value);
            if (lines.all) out = out.map(lines.all);
            if (grade.hsl) out = bands(out.map(within), grade.hsl);
            return out.map(value => within(value * (1 - 0.18 * fade) + 0.1 * fade));
        };
    }

    /** The colour a table gives, read between its steps. `table` holds bytes, red changing fastest. */
    function read(table, colour, offset = 0) {
        const at = colour.map(value => within(value) * (SIZE - 1)), low = at.map(value => Math.min(SIZE - 2, Math.floor(value))), share = at.map((value, part) => value - low[part]), out = [0, 0, 0];
        for (let corner = 0; corner < 8; corner += 1) {
            const step = [corner & 1, corner >> 1 & 1, corner >> 2], weight = step.reduce((sum, one, part) => sum * (one ? share[part] : 1 - share[part]), 1);
            const place = offset + ((low[0] + step[0]) + (low[1] + step[1]) * SIZE + (low[2] + step[2]) * SIZE * SIZE) * 3;
            for (let part = 0; part < 3; part += 1) out[part] += weight * table[place + part] / 255;
        }
        return out;
    }

    /**
     * One table for everything: the match of a clip (`match`), brightness, contrast and strength (`tone`, a colour matrix as text),
     * the settings (`grade`), and then a filter (`filter`, a table of bytes that starts at `offset`), in the order of the export.
     */
    function table({match = null, tone = '', grade = {}, filter = null, offset = 0}) {
        const made = new Uint8Array(SIZE ** 3 * 3), change = apply(grade), matrix = tone && tone.split(' ').map(Number), graded = textOf(grade) !== '';
        let place = 0;
        for (let blue = 0; blue < SIZE; blue += 1) for (let green = 0; green < SIZE; green += 1) for (let red = 0; red < SIZE; red += 1) {
            let colour = [red / (SIZE - 1), green / (SIZE - 1), blue / (SIZE - 1)];
            if (match) colour = colour.map((value, part) => within(value * match[part] / 1000 + match[part + 3] / 1000));
            if (matrix) colour = [0, 5, 10].map(row => within(matrix[row] * colour[0] + matrix[row + 1] * colour[1] + matrix[row + 2] * colour[2] + matrix[row + 4]));
            if (graded) colour = change(colour);
            if (filter) colour = read(filter, colour, offset);
            for (const value of colour) { made[place] = Math.round(value * 255); place += 1; }
        }
        return made;
    }

    // ─── What fits a picture ───

    /** The colours of a picture as numbers between 0 and 1, taken from RGBA bytes. */
    function measure(data) {
        const lights = [], sums = [0, 0, 0], squares = [0, 0, 0], middle = [0, 0, 0];
        let count = 0, plain = 0;
        for (let at = 0; at < data.length; at += 4) {
            const colour = [data[at] / 255, data[at + 1] / 255, data[at + 2] / 255], light = colour.reduce((sum, value, part) => sum + value * LIGHT[part], 0);
            lights.push(light); count += 1;
            colour.forEach((value, part) => { sums[part] += value; squares[part] += value * value; });
            // Greys tell what the light's own colour is: neither nearly black nor nearly white, and with little colour.
            if (light > 0.15 && light < 0.9 && Math.max(...colour) - Math.min(...colour) < 0.18) { plain += 1; colour.forEach((value, part) => { middle[part] += value; }); }
        }
        lights.sort((one, other) => one - other);
        const at = share => lights[Math.min(count - 1, Math.floor(share * count))], means = sums.map(sum => sum / count);
        return {dark: at(0.01), middle: at(0.5), light: at(0.99), means, spreads: squares.map((square, part) => Math.sqrt(Math.max(0, square / count - means[part] ** 2))),
                grey: plain > count * 0.05 ? middle.map(sum => sum / plain) : null};
    }

    /** Settings that make a picture use the whole range from dark to light and take a colour cast out, gently. */
    function automatic(seen) {
        const keep = (value, most) => Math.round(Math.max(-most, Math.min(most, value))), grade = {};
        grade.blacks = keep(-(seen.dark - 0.02) / 0.2 * 100, 60);
        grade.whites = keep((0.97 - seen.light) / 0.2 * 100, 60);
        grade.shadows = keep((0.42 - seen.middle) * 160, 45);
        if (seen.light > 0.98 && seen.middle > 0.6) grade.highlights = -25;
        if (seen.grey) {
            const [red, green, blue] = seen.grey;
            grade.temperature = keep((blue - red) / (0.25 * (blue + red)) * 60, 30);
            grade.tint = keep((green - (red + blue) / 2) / (0.26 * green) * 60, 18);
        }
        return grade;
    }

    /** What makes one picture's colours as strong and as light as another's, as the app keeps it for a clip. */
    function matching(own, wanted) {
        const gains = own.spreads.map((spread, part) => Math.max(0.5, Math.min(2, (wanted.spreads[part] + 0.02) / (spread + 0.02))));
        return [...gains.map(gain => Math.round(gain * 1000)), ...gains.map((gain, part) => Math.round(Math.max(-1, Math.min(1, wanted.means[part] - own.means[part] * gain)) * 1000))];
    }

    // ─── The graphics card ───

    const CORNERS = `attribute vec2 at; varying vec2 place;
        void main() { place = vec2(at.x + 1.0, 1.0 - at.y) / 2.0; gl_Position = vec4(at, 0.0, 1.0); }`;
    // The table lies in a flat picture: one square of red and green for each step of blue, side by side.
    const PIXEL = `precision highp float;
        varying vec2 place; uniform sampler2D picture, soft, colours; uniform float clarity, part, cut;
        const float S = ${SIZE}.0;
        vec3 at_blue(vec3 c, float slice) { return texture2D(colours, vec2((slice * S + c.r * (S - 1.0) + 0.5) / (S * S), (c.g * (S - 1.0) + 0.5) / S)).rgb; }
        void main() {
            // With a person, the picture is the upper half of its file, and the lower half is white where the person is.
            vec3 c = texture2D(picture, vec2(place.x, part < 1.0 ? clamp(place.y * part, 0.0, part - 0.001) : place.y)).rgb;
            float blue = c.b * (S - 1.0), low = min(floor(blue), S - 2.0);
            c = mix(at_blue(c, low), at_blue(c, low + 1.0), blue - low);
            if (clarity != 0.0) {
                vec3 s = texture2D(soft, place).rgb;
                float sb = s.b * (S - 1.0), sl = min(floor(sb), S - 2.0);
                s = mix(at_blue(s, sl), at_blue(s, sl + 1.0), sb - sl);
                c = clamp(c + clarity * (c - s), 0.0, 1.0);
            }
            float person = cut > 0.0 ? smoothstep(0.03, 0.97, texture2D(picture, vec2(place.x, clamp(0.5 + place.y * 0.5, 0.501, 1.0))).r) : 1.0;
            gl_FragColor = vec4(c * person, person);
        }`;
    const sizeOf = source => [source.videoWidth || source.naturalWidth || 0, source.videoHeight || source.naturalHeight || 0];

    /** A canvas that shows a clip with a table over it, or null when this PC's window has no such canvas. */
    /** With `cut` it shows only the person, and nothing where nobody is. */
    function painter(cut = false) {
        const canvas = document.createElement('canvas'), gl = canvas.getContext('webgl', {alpha: cut, antialias: false, preserveDrawingBuffer: true});
        if (!gl) return null;
        const made = gl.createProgram();
        for (const [kind, words] of [[gl.VERTEX_SHADER, CORNERS], [gl.FRAGMENT_SHADER, PIXEL]]) {
            const part = gl.createShader(kind);
            gl.shaderSource(part, words); gl.compileShader(part); gl.attachShader(made, part);
        }
        gl.linkProgram(made);
        if (!gl.getProgramParameter(made, gl.LINK_STATUS)) return null;
        gl.useProgram(made);
        gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
        const corner = gl.getAttribLocation(made, 'at');
        gl.enableVertexAttribArray(corner); gl.vertexAttribPointer(corner, 2, gl.FLOAT, false, 0, 0);
        const at = name => gl.getUniformLocation(made, name), sheets = ['picture', 'soft', 'colours'].map((name, unit) => {
            const sheet = gl.createTexture();
            gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, sheet);
            for (const [key, value] of [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR]]) gl.texParameteri(gl.TEXTURE_2D, key, value);
            gl.uniform1i(at(name), unit);
            return sheet;
        });
        const small = document.createElement('canvas'), blurred = document.createElement('canvas');
        let shown = null, drawn = '';
        return {canvas, draw(source, colours, clarity, tall, person = false) {
            const [width, whole] = sizeOf(source), height = person ? whole / 2 : whole;
            if (!width || (source.readyState ?? 4) < 2) return false;
            const scale = Math.min(1, Math.max(360, tall) / height, 1920 / Math.max(width, height)), size = [Math.max(2, Math.round(width * scale)), Math.max(2, Math.round(height * scale))];
            const now = [source.currentTime, source.src, size, clarity, person].join();
            if (now === drawn && colours === shown) return true;
            if (canvas.width !== size[0] || canvas.height !== size[1]) { [canvas.width, canvas.height] = size; gl.viewport(0, 0, ...size); }
            if (colours !== shown) {
                const flat = new Uint8Array(SIZE ** 3 * 4);
                for (let blue = 0; blue < SIZE; blue += 1) for (let green = 0; green < SIZE; green += 1) for (let red = 0; red < SIZE; red += 1) {
                    const from = (red + green * SIZE + blue * SIZE * SIZE) * 3, to = (green * SIZE * SIZE + blue * SIZE + red) * 4;
                    flat[to] = colours[from]; flat[to + 1] = colours[from + 1]; flat[to + 2] = colours[from + 2]; flat[to + 3] = 255;
                }
                gl.activeTexture(gl.TEXTURE2); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, SIZE * SIZE, SIZE, 0, gl.RGBA, gl.UNSIGNED_BYTE, flat);
                shown = colours;
            }
            gl.activeTexture(gl.TEXTURE0); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
            if (clarity) {
                // As in the export: made eight times smaller, blurred, and compared with the picture itself.
                [small.width, small.height] = [blurred.width, blurred.height] = [Math.max(2, Math.round(width / 8)), Math.max(2, Math.round(height / 8))];
                small.getContext('2d').drawImage(source, 0, 0, width, height, 0, 0, small.width, small.height);
                const paint = blurred.getContext('2d');
                paint.drawImage(small, 0, 0); paint.filter = 'blur(4px)'; paint.drawImage(small, 0, 0); paint.filter = 'none';
                gl.activeTexture(gl.TEXTURE1); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, blurred);
            }
            gl.uniform1f(at('clarity'), clarity); gl.uniform1f(at('part'), person ? 0.5 : 1); gl.uniform1f(at('cut'), cut ? 1 : 0);
            gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
            drawn = now;
            return true;
        }, free() { sheets.forEach(sheet => gl.deleteTexture(sheet)); gl.getExtension('WEBGL_lose_context')?.loseContext(); canvas.remove(); }};
    }

    /** Lay a table over the bytes of a small picture. */
    function paint(data, colours) {
        for (let at = 0; at < data.length; at += 4) {
            const colour = read(colours, [data[at] / 255, data[at + 1] / 255, data[at + 2] / 255]);
            data[at] = colour[0] * 255; data[at + 1] = colour[1] * 255; data[at + 2] = colour[2] * 255;
        }
    }

    return {SIZE, SLIDERS, BANDS, CURVES, WHEELS, textOf, parse, curve, apply, read, table, measure, automatic, matching, painter, paint};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionColour;
