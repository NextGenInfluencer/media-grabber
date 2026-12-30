/* Removes one colour, such as a green screen, from a layer in the Captions Studio preview.

   The graphics card does it for every picture that is shown, with the sums of the export engine's own
   filters (`_key_steps` in composition_render.py), so a change shows at once and matches the export. */
const CaptionLayerKey = (() => {
    const CORNERS = `attribute vec2 at; varying vec2 place;
        void main() { place = vec2(at.x + 1.0, 1.0 - at.y) / 2.0; gl_Position = vec4(at, 0.0, 1.0); }`;
    // `far` is how far a pixel's colour is from the key, from 0 to 1. A strong colour is compared by its tint alone, over a
    // pixel and its neighbours, so shadows on a green screen go too. Black, white and grey have no tint and are compared as they are.
    const PIXEL = `precision mediump float;
        varying vec2 place; uniform sampler2D picture; uniform vec2 dot_size; uniform bool by_tint; uniform vec2 tint; uniform vec3 colour;
        uniform float near, soft; uniform int spill;
        vec2 tint_of(vec3 c) { return vec2(-0.14822 * c.r - 0.29099 * c.g + 0.43922 * c.b, 0.43922 * c.r - 0.36779 * c.g - 0.07143 * c.b) + 128.0 / 255.0; }
        void main() {
            vec4 here = texture2D(picture, place);
            float far = 0.0;
            if (by_tint) {
                for (int down = -1; down <= 1; down++) for (int across = -1; across <= 1; across++)
                    far += length(tint_of(texture2D(picture, place + vec2(across, down) * dot_size).rgb) - tint) / 1.41421356 / 9.0;
            } else far = length(here.rgb - colour) / 1.7320508;
            float solid = soft > 0.0001 ? clamp((far - near) / soft, 0.0, 1.0) : step(near, far);
            if (spill == 1) here.g = min(here.g, max(here.r, here.b));
            if (spill == 2) here.b = min(here.b, max(here.r, here.g));
            solid *= here.a;
            gl_FragColor = vec4(here.rgb * solid, solid);
        }`;

    function program(gl) {
        const made = gl.createProgram();
        for (const [kind, words] of [[gl.VERTEX_SHADER, CORNERS], [gl.FRAGMENT_SHADER, PIXEL]]) {
            const part = gl.createShader(kind);
            gl.shaderSource(part, words);
            gl.compileShader(part);
            gl.attachShader(made, part);
        }
        gl.linkProgram(made);
        if (!gl.getProgramParameter(made, gl.LINK_STATUS)) throw Error(T('The preview could not start removing a colour: {details}', {details: gl.getProgramInfoLog(made)}));
        return made;
    }

    const sizeOf = source => [source.videoWidth || source.naturalWidth || 0, source.videoHeight || source.naturalHeight || 0];
    const LONGEST = 1440;  // a large picture is drawn at this size; the preview never shows it larger

    /** A canvas that shows a picture or a clip without one colour. `draw` does nothing until there is something to draw, and when nothing changed. */
    function keyer() {
        const canvas = document.createElement('canvas'), gl = canvas.getContext('webgl', {premultipliedAlpha: true, antialias: false});
        if (!gl) return null;  // this PC's window has no such canvas: the layer is shown as it is, and the export still removes the colour
        const made = program(gl), at = name => gl.getUniformLocation(made, name);
        gl.useProgram(made);
        gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
        const place = gl.getAttribLocation(made, 'at');
        gl.enableVertexAttribArray(place);
        gl.vertexAttribPointer(place, 2, gl.FLOAT, false, 0, 0);
        gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
        for (const [key, value] of [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR]]) {
            gl.texParameteri(gl.TEXTURE_2D, key, value);
        }
        let drawn = '';
        return {canvas, draw(source, key) {
            const [width, height] = sizeOf(source);
            if (!width || (source.readyState ?? 4) < 2) return;
            const now = JSON.stringify([key, source.currentTime, source.src, width]);
            if (now === drawn) return;
            drawn = now;
            const scale = Math.min(1, LONGEST / Math.max(width, height)), size = [Math.round(width * scale), Math.round(height * scale)];
            if (canvas.width !== size[0] || canvas.height !== size[1]) { [canvas.width, canvas.height] = size; gl.viewport(0, 0, ...size); }
            gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
            gl.uniform2f(at('dot_size'), 1 / width, 1 / height);
            gl.uniform1i(at('by_tint'), key.tint ? 1 : 0);
            gl.uniform2f(at('tint'), ...(key.tint || [0, 0]).map(value => value / 255));
            gl.uniform3f(at('colour'), ...key.colour.map(value => value / 255));
            gl.uniform1f(at('near'), key.near);
            gl.uniform1f(at('soft'), key.soft);
            gl.uniform1i(at('spill'), {green: 1, blue: 2}[key.spill] || 0);
            gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        }};
    }

    const hex = colour => '#' + colour.map(value => Math.round(value).toString(16).padStart(2, '0')).join('');

    /** The colours of a picture or clip as it is now, on a small canvas: {width, height, data}. Null while there is nothing to read. */
    function pixels(source, width, height) {
        if (!sizeOf(source)[0] || (source.readyState ?? 4) < 2) return null;
        const canvas = document.createElement('canvas');
        Object.assign(canvas, {width, height});
        const paint = canvas.getContext('2d', {willReadFrequently: true});
        paint.drawImage(source, 0, 0, width, height);
        return paint.getImageData(0, 0, width, height);
    }

    /**
     * The colour of a screen, judged by the picture's edge: strong colours of nearly one hue along at least a third of it, however
     * unevenly the screen is lit. The answer is the colour of its brighter half. Null when the edge has no such colour.
     */
    function edgeColour(image) {
        const {width, height, data} = image, hues = Array.from({length: 24}, () => []);
        let looked = 0;
        for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
            if (y > 0 && x > 0 && x < width - 1) continue;  // the top row and both sides: someone often stands on the bottom edge
            const at = (y * width + x) * 4, colour = [data[at], data[at + 1], data[at + 2]], [r, g, b] = colour, most = Math.max(...colour), range = most - Math.min(...colour);
            looked++;
            if (range < 40 || range < most * 0.4) continue;
            const hue = most === r ? ((g - b) / range + 6) % 6 : most === g ? (b - r) / range + 2 : (r - g) / range + 4;
            hues[Math.floor(hue * 4) % 24].push(colour);
        }
        const near = index => [...hues[(index + 23) % 24], ...hues[index], ...hues[(index + 1) % 24]];
        const screen = hues.map((_, index) => near(index)).sort((one, other) => other.length - one.length)[0];
        if (screen.length < looked / 3) return null;
        const light = screen.sort((one, other) => Math.max(...other) - Math.max(...one)).slice(0, Math.ceil(screen.length / 2));
        return hex([0, 1, 2].map(part => light.reduce((sum, colour) => sum + colour[part], 0) / light.length));
    }

    /** The colour at one place of a picture, given as shares of its width and height, averaged over the spot around it. */
    function colourAt(source, across, down) {
        const image = pixels(source, 160, 160);
        if (!image) return null;
        const sum = [0, 0, 0], x = Math.min(158, Math.max(1, Math.floor(across * 160))), y = Math.min(158, Math.max(1, Math.floor(down * 160)));
        for (let j = -1; j <= 1; j++) for (let i = -1; i <= 1; i++) for (let part = 0; part < 3; part++) sum[part] += image.data[((y + j) * 160 + x + i) * 4 + part] / 9;
        return hex(sum);
    }

    /** The colour of a picture's screen, or null when it has none. */
    function guess(source) {
        const image = pixels(source, 64, 64);
        return image && edgeColour(image);
    }

    return {keyer, guess, colourAt, edgeColour};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = CaptionLayerKey;
