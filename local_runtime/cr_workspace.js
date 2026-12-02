/* ChannelRecipe creator workspace. Presentation owns no engine or model policy. */
'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const all = selector => [...document.querySelectorAll(selector)];
  const boot = window.CR_WORKSPACE || {};
  const state = {catalog: null, setup: null, selected: null, inspected: null, input: 'idea', narration: 'ai',
    audio: '', featureDrafts: {}, captionsDrafts: {}, language: null, page: 'create', family: 'all', projectFilter: 'all',
    queue: [], jobs: [], studies: [], otherStudies: 0, busy: false, submitting: false, uploading: false,
    openJob: null, currentOutput: null, timer: null, refresh: null, optionalLoaded: false, projectNodes: new Map()};
  const STORAGE = 'channelrecipe.workspace.v1';
  const posterQueue = [];
  let posterLoads = 0;
  const posterObserver = typeof IntersectionObserver === 'function' ? new IntersectionObserver(entries => {
    for (const entry of entries) if (entry.isIntersecting) queuePoster(entry.target);
  }, {rootMargin:'160px'}) : null;
  function queuePoster(video) {
    if (state.page !== 'projects' || !video.isConnected || !video.dataset.previewPoster ||
        ['queued','loaded','unavailable'].includes(video.dataset.previewPosterState)) return;
    video.dataset.previewPosterState = 'queued'; posterQueue.push(video); pumpPosters();
  }
  function pumpPosters() {
    while (posterLoads < 2 && posterQueue.length) {
      const video = posterQueue.shift();
      if (!video.isConnected || state.page !== 'projects') {video.dataset.previewPosterState='idle';continue;}
      posterLoads++;
      loadPoster(video).finally(()=>{posterLoads--;pumpPosters();});
    }
  }
  async function loadPoster(video) {
    // Warm at most two local screenshot requests before assigning the native
    // poster. A transient busy decoder never becomes a permanently blank card.
    const url=video.dataset.previewPoster;
    for(let attempt=0;attempt<4;attempt++) {
      const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),15000);
      try {
        const response=await fetch(url,{headers:{'X-CR-Local-Token':boot.token||''},cache:'no-store',signal:controller.signal});
        if(response.status===503 && attempt<3) {
          const delay=Math.min(2,Math.max(1,Number(response.headers.get('Retry-After'))||1));
          await response.body?.cancel();clearTimeout(timer);
          await new Promise(resolve=>setTimeout(resolve,delay*1000));
          if(!video.isConnected || state.page!=='projects'){video.dataset.previewPosterState='idle';return;}
          continue;
        }
        if(!response.ok || !response.headers.get('Content-Type')?.startsWith('image/'))break;
        await response.blob();video.poster=url;video.dataset.previewPosterState='loaded';posterObserver?.unobserve(video);return;
      } catch (_) {break;} finally {clearTimeout(timer);}
    }
    video.dataset.previewPosterState='unavailable';posterObserver?.unobserve(video);
  }
  function visiblePosters() {
    if(state.page!=='projects')return;
    for(const video of all('.crw-video-preview')) {
      const bounds=video.getBoundingClientRect();
      if(bounds.bottom>=-160 && bounds.top<=innerHeight+160)queuePoster(video);
    }
  }
  function discardProject(saved) {const video=saved?.node.querySelector('video');if(video){video.pause();posterObserver?.unobserve(video);}saved?.node.remove();}
  const featureCopy = {
    youtube: ['Research footage', 'Find clips of the people, places and events in your story.'],
    stock: ['Stock footage', 'Use supporting footage for scenes without a specific source clip.'],
    ai_images: ['Generated imagery', 'Create illustrations or still images with your media account.'],
    motion: ['Motion graphics', 'Animated explanations in your recipe’s visual language.'],
    maps: ['Maps & routes', 'Show the places and journeys mentioned in the narration.'],
    headlines: ['Article highlights', 'Bring source articles and supported claims onto the screen.'],
    spotlight: ['Subject portraits', 'Introduce the people and subjects of the story.'],
    objects: ['Object visuals', 'Explain details with cutaways and isolated objects.'],
    vox: ['Graphic collage', 'Combine visual elements into explanatory compositions.'],
    threed: ['3D scenes', 'Directed and reviewed reconstructions of the story.'],
    depth: ['Image depth', 'Add depth and movement to generated imagery.'],
    sound: ['Sound design', 'Sound effects and available music underneath the narration.'],
    avatar: ['On-screen presenter', 'Use the configured presenter where this recipe supports it.']
  };
  function el(tag, cls, text) {const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n;}
  function text(id, value) {if ($(id)) $(id).textContent = value == null ? '' : String(value);}
  function hide(id, value) {if ($(id)) $(id).hidden = !!value;}
  // Create's problems, one line each (the owner's Windows test, 2026-10-26: two stops ran together in one paragraph, and
  // stayed on screen after the title or recipe they were about had changed: any change in the form clears them)
  function error(message) {const lines=(Array.isArray(message)?message:[message]).map(m=>String(m||'').trim()).filter(Boolean);
    $('crw-error').replaceChildren(...lines.map(m=>el('span','crw-error-line',m))); hide('crw-error', !lines.length);}
  function toast(message) {text('crw-toast', message); hide('crw-toast', false); clearTimeout(toast.timer); toast.timer = setTimeout(() => hide('crw-toast', true), 5500);}
  function encoded(value) {return encodeURIComponent(String(value));}
  function providerName(id) {return ({kie:'Kie.ai',atlas:'Atlas Cloud',original:''})[id] || '';}
  // "google/gemini-3-8-flash-tts" → "Gemini 3.8 Flash"; never show raw provider model ids.
  function friendlyModel(id) {
    const tail = String(id || '').split('/').pop().replace(/-(tts|preview|latest)$/i,'');
    if (!tail) return '';
    const m = tail.match(/^(gemini|eleven(?:labs)?|eleven_)[-_]?(.*)$/i);
    const words = (m ? (m[1].toLowerCase().startsWith('gemini') ? 'Gemini ' : 'ElevenLabs ') + m[2] : tail)
      .replace(/(\d)-(\d)/g,'$1.$2').replace(/[-_]+/g,' ').trim();
    return words.replace(/\b([a-z])/g, c => c.toUpperCase());
  }
  const DISCORD_URL = 'https://discord.gg/aUbazAAqw3';
  function number(id, fallback, min, max) {const v = Number($(id)?.value); return Math.max(min, Math.min(max, Number.isFinite(v) ? Math.round(v) : fallback));}
  function checked(id) {return $(id)?.checked === true;}
  function familyKey(value) {return ({'data & graphics': 'data', 'learned style': 'custom', 'my styles': 'custom'})[String(value).toLowerCase()] || String(value).toLowerCase();}
  function elapsed(seconds) {const v = Math.max(0, Math.round(Number(seconds) || 0)); return v < 60 ? `${v}s` : `${Math.floor(v / 60)}m ${v % 60}s`;}
  function date(value) {const d = new Date(Number(value) * 1000); return Number.isNaN(d.getTime()) ? '' : d.toLocaleString(undefined, {month: 'short', day: 'numeric', hour:'numeric', minute:'2-digit'});}
  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {}); headers.set('X-CR-Local-Token', boot.token || '');
    let body = options.body;
    if (body != null && !(body instanceof FormData)) {headers.set('Content-Type', 'application/json'); body = JSON.stringify(body);}
    const r = await fetch(path, {...options, headers, body, cache: 'no-store'});
    let data; try {data = await r.json();} catch (_) {throw new Error('The studio could not read this response. Check that your launcher is still open.');}
    if (!r.ok) {const e = new Error(data.error || 'This request could not complete.'); e.details = data; throw e;}
    return data;
  }
  function chooseGroup(selector, attribute, value) {
    for (const button of all(selector)) {const active = button.dataset[attribute] === value; button.classList.toggle('is-selected', active); button.setAttribute('aria-pressed', String(active));}
  }
  function rows() {const result = [...(state.catalog?.channels || [])]; if (state.catalog?.automatic) result.push(state.catalog.automatic); return result;}
  function identity(recipe) {return recipe.presentation_id || (recipe.art_url?.endsWith('/automatic.svg') ? 'automatic' : recipe.name);}
  function findRecipe(id) {return rows().find(r => identity(r) === id || r.name === id);}
  function featureValues() {const out = {}; for (const input of all('#crw-features input')) out[input.dataset.feature] = input.checked; return out;}
  function strict(recipe = state.selected) {return recipe?.visual_policy === 'reference_only' || recipe?.visual_policy_label === 'Reference animation only';}
  // The recipe's character, changed for one video (cr_character.py). The recipe's picture of its character goes with
  // every still and keeps the face the same, so new words draw the new character once in the recipe's style (or the
  // creator uploads a picture) and that picture replaces the recipe's. A customer (Discord, 2026-10-24) couldn't
  // change the character through Extra instructions.
  const castOf = (r) => Array.isArray(r?.character) ? r.character.join('\n') : String(r?.character || '');
  const castKey = (v) => String(v || '').replace(/[—–]/g, '-').replace(/[‘’]/g, "'").replace(/[“”]/g, '"').toLowerCase().split(/\s+/).filter(Boolean).join(' ');
  function characterChanged() {const own = castOf(state.selected), v = castKey($('crw-character').value); return !!v && v !== castKey(own) && v !== castKey(own.slice(0, 4000));}
  // What a picture does in this recipe (cr_character.picture_use): with every drawn picture ("stills"), read into a Roblox
  // Story Short's main avatar ("avatar"), only the drawn pictures of a designed 3D cast ("partial"), or nothing ("none":
  // the inputs give way to why). Never accepted silently (the owner, 2026-10-28).
  const pictureUse = (r = state.selected) => r?.character_picture?.use || 'stills';
  function characterMode() {
    const use = pictureUse(), sec = $('crw-character-section');
    for (const n of sec.children) if (n.id !== 'crw-character-status') n.hidden = use === 'none';
    sec.querySelector('.crw-character-actions').hidden = use === 'none' || use === 'avatar';   // a drawn sheet is for drawn pictures
    sec.querySelector('p.crw-field-help:not(#crw-character-status)').hidden = use !== 'stills';
    $('crw-character').placeholder = use === 'avatar' ? 'Optional: anything about your avatar the picture doesn’t show.'
      : 'Who appears in every picture: their age, hair, face, clothes and one detail that makes them recognisable.';
  }
  function characterView(message) {
    characterMode();
    const r = state.selected || {}, pick = $('crw-character-image').value, row = (state.characters || []).find(x => x.rel === pick), changed = characterChanged();
    const use = pictureUse(r), say = r.character_picture?.say || '';
    if (message == null && (use === 'none' || use === 'avatar')) {text('crw-character-status', use === 'avatar' && !pick ? 'Upload a picture of your avatar. ' + say : say); const art0 = $('crw-character-art'); art0.hidden = !(row && use === 'avatar'); if (row && use === 'avatar') art0.src = row.src; return;}
    const src = row ? row.src : (!changed && r.character_image ? `/char/${encoded(r.name)}` : ''), art = $('crw-character-art');
    art.hidden = !src; if (src && art.getAttribute('src') !== src) art.src = src;
    $('crw-character-draw').disabled = !changed || !!state.drawing;
    text('crw-character-status', message != null ? message : pick ? 'This picture decides how your character looks in every picture of this video.'
      : changed && r.character_image ? 'Studio draws your character from these words in this recipe’s style (one picture, about $0.02) and keeps them in every picture of the video. Press Draw this character to see them first.'
      : changed ? 'Your words describe the character in every picture.' : r.character_image ? 'The recipe’s own character. Change the words or upload a picture to change who appears.' : '');
    if (message == null && use === 'partial') text('crw-character-status', [$('crw-character-status').textContent, say].filter(Boolean).join(' '));
  }
  function addCharacter(row) {
    state.characters = [row, ...(state.characters || []).filter(x => x.rel !== row.rel)];
    let o = [...$('crw-character-image').options].find(x => x.value === row.rel);
    if (!o) {o = el('option', '', row.label || row.file); o.value = row.rel; $('crw-character-image').append(o);}
    $('crw-character-image').value = row.rel; if (row.text) $('crw-character').value = row.text;
  }
  function save() {
    if (!state.selected) return;
    state.featureDrafts[state.selected.name] = featureValues();
    const draft = {recipe: identity(state.selected), title: $('crw-title').value, script: $('crw-script').value,
      batch: $('crw-batch-titles').value, minutes: $('crw-minutes').value, input: state.input,
      extra: $('crw-extra').value, features: state.featureDrafts, captionsByRecipe: state.captionsDrafts,
      ...(typeof state.captionsAll === 'boolean' ? {captions: state.captionsAll} : {}),   // an older draft's switch
      description: checked('crw-description'), thumbnails: checked('crw-thumbnails'),
      thumbnailCount: $('crw-thumbnail-count').value, chapters: $('crw-chapters').value,
      sources: checked('crw-sources'), sourceCount: $('crw-source-count').value,
      fast: checked('crw-fast-toggle'), adaptive: checked('crw-adaptive')};
    try {localStorage.setItem(STORAGE, JSON.stringify(draft));} catch (_) {}
  }
  function restore() {
    let d = {}; try {d = JSON.parse(localStorage.getItem(STORAGE) || '{}') || {};} catch (_) {}
    state.featureDrafts = d.features && typeof d.features === 'object' ? d.features : {};
    // captions are chosen per recipe (a style may have none by design); an older draft's one switch is the fallback
    state.captionsDrafts = d.captionsByRecipe && typeof d.captionsByRecipe === 'object' ? d.captionsByRecipe : {};
    state.captionsAll = typeof d.captions === 'boolean' ? d.captions : undefined;
    for (const [id, key] of [['crw-title','title'],['crw-script','script'],['crw-batch-titles','batch'],['crw-extra','extra'],
      ['crw-minutes','minutes'],['crw-thumbnail-count','thumbnailCount'],['crw-chapters','chapters'],['crw-source-count','sourceCount']])
      if (typeof d[key] === 'string') $(id).value = d[key];
    for (const [id, key] of [['crw-description','description'],['crw-thumbnails','thumbnails'],
      ['crw-sources','sources'],['crw-fast-toggle','fast'],['crw-adaptive','adaptive']]) if (typeof d[key] === 'boolean') $(id).checked = d[key];
    setInput(d.input === 'script' ? 'script' : 'idea', false);
    return d;
  }
  function setInput(mode, persist = true) {state.input = mode; chooseGroup('[data-input-mode]', 'inputMode', mode); hide('crw-script-panel', mode !== 'script');
    text('crw-title-help', mode === 'script' ? 'Write it like a YouTube title. Your script below is what the video says.' : 'Write it like a YouTube title. Studio researches and writes the video from it.');
    if (persist) save();}
  async function setNarration(mode) {
    state.narration = mode; chooseGroup('[data-narration-mode]', 'narrationMode', mode);
    hide('crw-narration-ai', mode !== 'ai'); hide('crw-narration-own', mode !== 'own'); shortsMode();
    if (mode === 'own' && !$('crw-audio-recent').dataset.loaded) {
      try {const result = await api('/api/voiceovers'); const records = result.voiceovers || result.items || [];
        for (const row of records) {const o = el('option', '', `${row.name} · ${Math.round(row.seconds || 0)}s`); o.value = row.id; $('crw-audio-recent').append(o);}
        $('crw-audio-recent').dataset.loaded = '1';
      } catch (e) {text('crw-audio-status', e.message);}
    }
    summary(); gate();
  }
  function tags(id, values) {const n = $(id); n.replaceChildren(...(values || []).slice(0, 4).map(v => el('span', 'crw-tag', v)));}
  // Shorts recipes (family "Shorts"): a vertical Short of 15-60 seconds; the long-form options don't apply
  // a style cloned from a Shorts recipe is one too (its family says Animation or My styles): JP's Roblox clones showed
  // the minutes picker and every Short came out at the recipe's own length (2026-10-30)
  const isShort = (r) => String(r?.family || '') === 'Shorts' || Number.isFinite(r?.short_seconds);
  const shortMax = (r) => Number(r?.short_max) || 60;   // the longest Short its recipe makes (Roblox Story Shorts: 3 min)
  const isRanking = (r) => !!r?.ranking;   // Ranking Shorts: real clips counted down; their length comes from the clips
  // My recording: every long-video recipe, and the Shorts recipes a recording can narrate (Roblox Story Shorts, Primo
  // 2026-10-29: his own pitched take); the other Shorts write and voice their own narration (catalog own_recording)
  const takesRecording = (r) => !isShort(r) || r?.own_recording === true;
  // My script: every long-video recipe, and the Shorts that narrate it word for word (catalog own_script)
  const takesScript = (r) => !isShort(r) || r?.own_script === true;
  const scriptSetsLength = () => state.input === 'script' && !!$('crw-script').value.trim();
  const SHORT_ONLY_HIDDEN = ['crw-fast-section','crw-palette-section','crw-avatar-section','crw-character-section','crw-offer-section','crw-cta-section','crw-pictures-section'];
  function shortsMode() {
    const s = isShort(state.selected), rk = isRanking(state.selected);
    // The owner couldn't find "Create several videos" for a batch of ranking ideas: for Ranking Shorts it says what it is.
    text('crw-batch-label', rk ? 'Queue more topics (up to 15, one per line)' : 'Create several videos');
    $('crw-batch-titles').placeholder = rk ? 'Ranking the Funniest Dog Moments\nRanking the Best Bunny Moments' : 'One additional title per line';
    // a Short narrated by the creator's recording is as long as the recording: no length to choose
    const own = takesRecording(state.selected), ownButton = document.querySelector('[data-narration-mode="own"]');
    if (ownButton) ownButton.hidden = !own;
    if (!own && state.narration === 'own') setNarration('ai');
    const scriptButton = document.querySelector('[data-input-mode="script"]');
    if (scriptButton) scriptButton.hidden = !takesScript(state.selected);
    if (!takesScript(state.selected) && state.input === 'script') setInput('idea');
    // a Short that reads the creator's script is as long as the script: no length to choose either
    hide('crw-short-duration', !s || rk || state.narration === 'own' || scriptSetsLength()); hide('crw-long-duration', s);
    const most = shortMax(state.selected); $('crw-seconds').max = most;
    for (const b of all('[data-seconds]')) b.hidden = Number(b.dataset.seconds) > most; hide('crw-ranking-ranks', !rk); hide('crw-ranking-section', !rk);
    const tall = s || !!state.selected?.vertical;   // a style learned from Shorts is vertical too, at any length
    text('crw-canvas-label', tall ? '9:16 vertical' : '16:9 landscape'); text('crw-summary-canvas', tall ? '9:16 vertical' : '16:9 landscape');
    if (s) for (const id of SHORT_ONLY_HIDDEN) hide(id, true);
    if (s && pictureUse() === 'avatar') hide('crw-character-section', strict());    // Roblox Story Shorts: your avatar
  }
  function selectRecipe(recipe, persist = true) {
    if (state.selected) state.featureDrafts[state.selected.name] = featureValues();
    const fresh = !state.selected || state.selected.name !== recipe?.name;
    if (fresh && state.selected) error('');                       // another recipe: the last one's problems don't apply
    state.selected = recipe;
    if (fresh && isShort(recipe) && recipe.short_seconds) { $('crw-seconds').value = Math.min(recipe.short_seconds, shortMax(recipe)); chooseGroup('[data-seconds]', 'seconds', $('crw-seconds').value); }   // its own length
    text('crw-selected-name', recipe.label); text('crw-selected-description', recipe.description || recipe.tagline);
    recipePreview($('crw-selected-art'),recipe);
    tags('crw-selected-tags', recipe.capabilities);
    text('crw-selected-policy', recipe.visual_policy_label || ''); hide('crw-selected-policy', !recipe.visual_policy_label);
    const automatic = identity(recipe) === 'automatic'; hide('crw-adaptive-section', !recipe.auto_style);
    if (automatic) $('crw-adaptive').checked = true;
    const featureDefinitions = state.catalog?.features || [];
    // a style drawn by its own code: sound design is the only source that changes its video
    const listed = Array.isArray(recipe.features?.offered) ? recipe.features.offered : featureDefinitions.filter(f => !f.explicit).map(f => f.key);
    const offered = recipe.coded ? listed.filter(k => k === 'sound') : listed;
    const defaults = Array.isArray(recipe.features?.on) ? recipe.features.on : offered;
    const stored = state.featureDrafts[recipe.name] || {};
    const group = $('crw-features'); group.replaceChildren();
    for (const key of offered) {
      const f = featureDefinitions.find(v => v.key === key) || {key, label: key};
      const copy = featureCopy[key] || [f.label, 'An available option for this visual recipe.'];
      const label = el('label', 'crw-feature'); const input = el('input'); input.type = 'checkbox'; input.dataset.feature = key;
      input.checked = typeof stored[key] === 'boolean' ? stored[key] : defaults.includes(key);
      const body = el('span'); body.append(el('strong', '', copy[0]), el('small', '', copy[1])); label.append(input, body);
      if (state.catalog?.caps?.features?.[key]?.ok === false) {label.classList.add('is-unavailable'); body.append(el('small', 'crw-account-warning', 'Account setup needed before using this option'));}
      input.addEventListener('change', () => {if (key === 'ai_images' && !input.checked) {const depth = group.querySelector('[data-feature="depth"]'); if (depth) depth.checked = false;} if (key === 'depth' && input.checked) {const images = group.querySelector('[data-feature="ai_images"]'); if (images) images.checked = true;} updateOptional(); save(); summary();});
      group.append(label);
    }
    // Burned-in captions start at the recipe's own choice: a style with none (like its channel) starts off and says
    // so; switching it on asks for them on this video (they are burned in anyway, cr_captions).
    const chosenCaptions = state.captionsDrafts[recipe.name];
    $('crw-captions').checked = typeof chosenCaptions === 'boolean' ? chosenCaptions : recipe.captions !== false && state.captionsAll !== false;
    captionsNote();
    text('crw-features-note', strict(recipe) ? 'Every visual scene uses your learned animation kit. Narration, captions and sound remain available.' : 'Choose the sources this recipe can use. Account requirements are checked before generation.');
    $('crw-character').value = castOf(recipe); $('crw-character-image').value = ''; characterView();
    hide('crw-panels-section', !recipe.panels); if (recipe.panels) loadPanels();
    const pics = recipe.pictures; hide('crw-pictures-section', !pics || strict(recipe));
    if (pics) {const r = $('crw-pictures'); r.min = pics.floor; r.max = pics.ceiling; r.value = pics.default; showPictures();}
    updateOptional(); summary(); gate(); if (persist) save();
  }
  // one AI picture at the creator's Setup image model (the catalog's picture_price: Nano Banana Pro is ~$0.09)
  function pictureUsd() {const v = Number(state.catalog?.picture_price?.usd || state.catalog?.prices?.picture); return v > 0 ? v : 0.02;}
  // The YouTube thumbnails, said in the summary with their cost and a one-click Turn off/on (Swapnil, 2026-10-29: he
  // didn't want them, to save Kie credits, and the switch sat folded away under Captions & publishing). The choice
  // is remembered with the others; a video made without them shows a frame of itself in Projects and the library.
  function thumbsSummary() {
    const r = state.selected, on = checked('crw-thumbnails'), n = number('crw-thumbnail-count', 2, 1, 4);
    hide('crw-summary-thumbs-row', !r || isShort(r));
    const usd = n * pictureUsd();
    text('crw-summary-thumbs', on ? `${n} YouTube thumbnail${n === 1 ? '' : 's'} (about $${usd.toFixed(2)} in pictures)` : 'Off · saves their picture credits');
    text('crw-summary-thumbs-toggle', on ? 'Turn off' : 'Turn on');
    text('crw-thumbnails-help', `Each thumbnail is one AI picture on your image account (about $${pictureUsd().toFixed(2)}). Turn this off to skip them and save those credits: Projects and your library show a frame of the video instead.`);
  }
  function showPictures() {
    const pics = state.selected?.pictures; if (!pics) return; const v = Number($('crw-pictures').value);
    text('crw-pictures-value', `· ${v}`);
    text('crw-pictures-help', `The recipe draws ${pics.default} a minute. Fewer pictures cost less (about $${(v * pictureUsd()).toFixed(2)} a minute in pictures); never fewer than ${pics.floor}, so each picture stays on its own words.`);
  }
  function threedLook(features) {
    const v = $('crw-palette').value;
    if (!v || !features.threed || strict()) return '';
    if (v.startsWith('look:')) return v.slice(5);
    return v.startsWith('studio:') ? 'studio_color' : 'documentary';      // a palette's colours need a colour look
  }
  function withPalette(extra, features) {
    const palette = $('crw-palette').value;
    if (!palette || palette.startsWith('look:') || !features.threed || strict()) return extra;
    const colours = palette.startsWith('studio:') ? palette.slice(7) : palette;
    return (extra ? extra + '\n' : '') + `3D SCENE PALETTE: every 3D scene uses only ${colours}; keep it minimal and contrasting.`;
  }
  function ctaValue() {
    if (!checked('crw-cta-on')) return null;
    const what = $('crw-cta-what').value.trim(), link = $('crw-cta-link').value.trim();
    if (!what) throw new Error('Say what you are promoting, or switch the call to action off.');
    if (!/^https?:\/\/\S{3,}$/.test(link)) throw new Error('Give your call to action a full link, starting with https://.');
    return {what, link, count: Number($('crw-cta-count').value) || 1, image: state.ctaImage || ''};
  }
  function showPanels(set) {
    state.panels = set ? set.id : ''; const strip = $('crw-panels-strip'); strip.replaceChildren();
    if (set) {
      text('crw-panels-status', `${set.count} panels ready · ${set.name}`);
      for (let n = 1; n <= Math.min(set.count, 8); n++) {const img = el('img'); img.alt = `Panel ${n}`; img.loading = 'lazy'; img.src = `/cr-workspace/panels/${encoded(set.id)}/${n}.jpg`; strip.append(img);}
    } else text('crw-panels-status', '');
    gate();
  }
  async function loadPanels() {
    if ($('crw-panels-recent').dataset.loaded) return;
    try {
      const result = await api('/cr-workspace/panels'); state.panelSets = result.panels || [];
      for (const set of state.panelSets) {const o = el('option', '', `${set.name} · ${set.count} panels`); o.value = set.id; $('crw-panels-recent').append(o);}
      $('crw-panels-recent').dataset.loaded = '1';
    } catch (e) {text('crw-panels-status', e.message);}
  }
  // The video's language (cr_language): its script, voice, captions and words on screen. Create starts at the language
  // the creator chose last (Studio keeps it), else at the recipe's own; a choice here is kept for the next videos.
  function languageName(id) {return (state.catalog?.languages || []).find(l => l.id === id)?.name || 'English';}
  function languageView() {
    // every recipe offers the languages all its fonts draw, plus its own (a Czech channel speaks Czech)
    const box = $('crw-language'), own = state.selected?.language || 'en';
    const list = (state.catalog?.languages || []).filter(l => l.offered !== false || l.id === own);
    if (list.length && box.dataset.recipe !== own) {
      box.replaceChildren(...list.map(l => {const o = el('option', '', l.native && l.native !== l.name ? `${l.name} · ${l.native}` : l.name); o.value = l.id; return o;}));
      box.dataset.recipe = own;
    }
    // a ready-made Shorts recipe whose own pipeline doesn't take a language yet (any_language false) speaks its own
    const pipelineShort = isShort(state.selected) && state.selected?.short_seconds != null && !state.selected?.any_language;
    const want = pipelineShort ? own : [state.language, state.catalog?.default_language, own, 'en'].find(id => id && [...box.options].some(o => o.value === id));
    if (want && box.value !== want) box.value = want;
    box.disabled = pipelineShort;
    const lang = box.value || 'en', name = languageName(lang);
    text('crw-language-help', pipelineShort && isRanking(state.selected) ? 'Ranking Shorts speak the language you type the topic in: type it in Spanish, for example, for a Short in Spanish.'
      : pipelineShort ? `${state.selected.label || 'This Shorts recipe'} speaks ${name} for now: its Shorts are written, voiced and captioned by their own pipeline. Video recipes and styles written in code can be made in your language.`
      : state.narration === 'own' ? `The language of your recording. Its captions are timed in ${name}, and the words on screen are in ${name}.`
      : lang === 'en' ? 'The script, the voice, the captions and the words on screen. Studio keeps your choice for your next videos.'
      : `The script, the voice, the captions and the words on screen are all in ${name}. Choose voice plays its samples in English; every voice reads your video in ${name}.`);
    text('crw-summary-language', pipelineShort && isRanking(state.selected) ? 'The topic’s language' : name);
  }
  function captionsNote() {
    const none = state.selected?.captions === false, cloud = state.renderOn === 'cloud' && state.cloudInfo?.available && !cloudBlock();
    text('crw-captions-note', !none ? '' : !checked('crw-captions') ? 'This style has no captions, like its channel. Switch this on to add them to a video.'
      : cloud ? 'This style has no captions, like its channel, and Studio Cloud renders it that way. Render on this computer to add them.'
      : 'This style has no captions, like its channel. They will be added to this video.');
    hide('crw-captions-note', !none);
  }
  function updateOptional() {
    const features = featureValues(); hide('crw-fast-section', !features.threed || strict());
    hide('crw-palette-section', !features.threed || strict());
    hide('crw-avatar-section', !features.avatar || strict());
    hide('crw-character-section', strict());
    hide('crw-offer-section', $('crw-offer').options.length<2 || !features.avatar || strict());
    hide('crw-description-options', !checked('crw-description')); hide('crw-thumbnail-options', !checked('crw-thumbnails'));
    text('crw-fast-status', checked('crw-fast-toggle') ? 'Fast mode is on for every 3D scene.' : state.fastReady ? 'Standard scene rendering is selected.' : '');
    shortsMode();
  }
  // Fast mode needs a one-time local install and test render (no Claude or
  // media usage). Offer it right here, where the switch is.
  let fastTimer = null;
  async function refreshFast() {
    let data; try {data = await api('/cr-renderer');} catch (_) {return;}
    const running = ['installing', 'checking', 'rendering'].includes(data.setup?.state), failed = data.setup?.state === 'failed';
    state.fastReady = !!data.ready && !running;
    const toggle = $('crw-fast-toggle');
    if (!state.fastReady && toggle.checked) toggle.checked = false;
    toggle.disabled = !state.fastReady;
    hide('crw-fast-setup', state.fastReady);
    text('crw-fast-setup-status', running ? (data.setup?.message || 'Setting up Fast mode…')
      : failed ? data.setup.message
      : 'Fast mode needs a one-time setup on this computer. It installs the fast graphics engine and renders a short test. It doesn\'t use your Claude or media accounts, and takes a few minutes.');
    const button = $('crw-fast-install');
    button.disabled = running || !!data.busy;
    button.textContent = running ? 'Setting up…' : failed ? 'Try setup again' : 'Set up Fast mode';
    clearTimeout(fastTimer); if (running) fastTimer = setTimeout(refreshFast, 2000);
    updateOptional(); summary();
  }
  function summary() {
    const r = state.selected; text('crw-summary-title', $('crw-title').value.trim() || 'Your next video');
    text('crw-summary-recipe', r?.label || 'Choose a recipe');
    // My script: the words set the length, not the minutes chosen (a 1-minute choice made a 1:24 video from 161 words,
    // the owner's Windows test, 2026-10-26), so the page says how long it reads at the style's pace
    const scriptWords = state.input === 'script' ? $('crw-script').value.trim().split(/\s+/).filter(Boolean).length : 0;
    const pace = Number(r?.wpm) >= 80 && Number(r?.wpm) <= 260 ? Number(r.wpm) : 150;      // the style's words a minute
    const scriptMinutes = scriptWords ? scriptWords / pace : 0;
    const reads = scriptMinutes ? (scriptMinutes < 1 ? `about ${Math.max(5, Math.round(scriptMinutes * 60 / 5) * 5)} seconds` : `about ${Math.round(scriptMinutes * 10) / 10} minutes`) : '';
    text('crw-script-length', reads ? `${scriptWords} words: ${reads} of video at this style's reading pace. Your script sets the length.` : '');
    hide('crw-script-length', !reads);
    text('crw-summary-duration', reads && state.narration !== 'own' && !isRanking(r) ? reads[0].toUpperCase() + reads.slice(1) + ' (your script)' : isRanking(r) ? `${number('crw-ranks',5,3,10)} ranked clips` : isShort(r) && state.narration !== 'own' ? (n => n % 60 || n < 120 ? `${n} seconds` : `${n / 60} minutes`)(number('crw-seconds',25,15,shortMax(r))) : state.narration === 'own' ? 'Length of your recording' : (m => `${m} minute${m === 1 ? '' : 's'}`)(number('crw-minutes',10,1,60)));
    thumbsSummary();
    text('crw-summary-visuals', strict(r) ? 'Reference animation throughout' : Object.entries(featureValues()).filter(([k,v]) => v && k !== 'sound').map(([k]) => (featureCopy[k] || [k])[0]).join(', ') || 'Recipe defaults');
    // a cloned style reads with its own narrator (the kind of voice its channel has), else the account's voice
    const narrator = state.selected?.narrator || state.setup?.narration?.voice;
    if (narrator) text('crw-narration-name', state.selected?.narrator ? `${narrator} · this style's narrator` : narrator);
    text('crw-summary-voice', state.narration === 'own' ? 'Your uploaded narration' : narrator || 'Connected narration account');
    text('crw-summary-renderer', state.renderOn==='cloud' && state.cloudInfo?.available && !cloudBlock() ? 'Studio Cloud' : checked('crw-fast-toggle') && featureValues().threed && !strict() ? 'Fast mode · local render' : 'Local render');
    footageNote(); threedNote(); frameCheckNote(); languageView();
  }
  // A 3D video's time is mostly Claude's: it directs every shot, then reviews them in rounds (a customer's 2-minute 3D
  // video spent 84 of its 116 minutes in Claude Opus, 2026-10-25). Said before Create, with Quicker 3D review. Sections
  // of about 50 s, three at a time; one Claude round took 8-22 minutes on customers' runs (a 2-minute video's calls
  // alone were ~69 min); Quicker 3D review measured 22-32% less, not half.
  const LONG_3D_MINUTES = 8;
  function threedEstimate(minutes, quick) {
    const groups = Math.max(1, Math.ceil(minutes * 60 * 0.85 / 50 / 3)), rounds = quick ? 1 : 3;
    const calls = (1 + rounds) * groups, nearest = v => Math.max(5, Math.round(v / 5) * 5);
    return [nearest(calls * 8), nearest(calls * 22)];
  }
  function threedNote() {
    const r = state.selected, on = !!(r && featureValues().threed && !strict(r) && !isShort(r) && !isRanking(r));
    hide('crw-threed-note', !on);
    if (!on) return;
    const minutes = number('crw-minutes',10,1,60), [lo, hi] = threedEstimate(minutes, checked('crw-threed-quick'));
    // a long 3D video can outlast one Claude Pro usage window (Swapnil's 18 minutes, 2026-10-29): said plainly, with
    // what Studio does when the limit stops it
    const long = minutes > LONG_3D_MINUTES ? ` On a Claude Pro plan a ${minutes}-minute 3D video can take more than one 5-hour usage window. When the limit stops it, Studio keeps everything made so far, finished 3D review rounds too, and you can carry it on where it stopped once your limit resets.${checked('crw-threed-quick') ? '' : ' Quicker 3D review uses less.'}` : '';
    text('crw-threed-note', `3D adds about ${lo} to ${hi} minutes of Claude work to a ${minutes}-minute video, plus rendering: Claude directs every shot and reviews them, on your Claude plan. Quicker 3D review (Creative direction, 3D look) does one review round: about a quarter to a third less.${long}`);
  }
  // Research footage watches YouTube videos on the creator's video-model account before the video is made: what that
  // adds, said before Create (a customer's 10-minute video watched clips for 22 hours, 2026-10-25). The numbers are
  // Studio's own budget for the length (cr_watch.budget, sent with the catalog).
  function footageNote() {
    const r = state.selected, b = (state.catalog?.footage_watch || [])[number('crw-minutes',10,1,60) - 1];
    const on = !!(r && b && featureValues().youtube && !strict(r) && !isShort(r) && !isRanking(r) && state.narration !== 'own');
    hide('crw-footage-note', !on);
    if (on) text('crw-footage-note', `Research footage adds about ${b.typical_minutes[0]} to ${b.typical_minutes[1]} minutes to a ${b.minutes}-minute video: Studio watches up to ${b.videos} YouTube videos on your video-model account to find its clips. It stops watching after ${b.stop_minutes} minutes and goes on with what it found. If Kie's video watcher isn't answering, ChannelRecipe's own watcher takes over, from your plan's monthly clip watches (at most 20 a video, never your credits).` + (state.catalog?.footage_watcher?.note ? ' ' + state.catalog.footage_watcher.note : ''));
  }
  // A style drawn by its own code (Studio 109): before each minute is drawn, Claude looks at its frames and re-plans it
  // once when it shows the wrong place, broken words or a frozen picture. Its Claude time is said before Create; the
  // switch is Studio's setting for every new video (cr_animated2d.frame_check_default), sent with each video too.
  function frameCheckNote() {
    const r = state.selected, c = r?.frame_check, on = !!(r && c && !isRanking(r));
    hide('crw-frame-check-note', !on);
    if (!on) return;
    const box = $('crw-frame-check');
    if (box.dataset.style !== r.name) { box.checked = c.on !== false; box.dataset.style = r.name; }
    const minutes = isShort(r) ? 1 : number('crw-minutes',10,1,60), per = Array.isArray(c.per_minute) ? c.per_minute : [1, 2.5];
    const lo = Math.max(1, Math.round(minutes * per[0])), hi = Math.max(2, Math.round(minutes * per[1]));
    text('crw-frame-check-text', box.checked ? `Before each minute is drawn, Claude looks at its frames and re-plans it once if it shows the wrong place, broken words or a frozen picture: about ${lo} to ${hi} more minutes of Claude time for this video, on your Claude plan, no money.` : 'Off: each minute is drawn as planned, without Claude looking at its frames first. Studio keeps this for every new video until you switch it on.');
  }
  function gate() {
    const ready = state.setup?.readiness?.ready === true;
    const needsPanels = !!state.selected?.panels && !state.panels;
    // While Studio makes a video (or learns a style), Create adds this one to the queue: Studio makes them one at a
    // time, so the creator can queue several and walk away (cr_queue).
    const blocked = state.submitting || state.uploading || state.drawing || state.claudeBusy || !state.catalog || !ready || (state.narration === 'own' && !state.audio) || needsPanels || cloudShort();
    $('crw-create').disabled = blocked;
    if (!state.submitting) createLabel();
    let message = state.claudeBusy ? state.claudeBusy : !state.catalog ? 'Loading your visual recipes…' : !ready && mustUpdate() ? 'A new Studio is out. Press Update now at the top of this page to keep making new videos: it takes a minute and keeps your projects.' : !ready ? (state.setup?.readiness?.blockers || ['Finish account setup before creating a video.']).join(' ') : state.narration === 'own' && !state.audio ? 'Choose a narration recording to continue.' : needsPanels ? 'Choose your panels to continue.' : cloudShort() ? 'Top up your Studio Cloud balance first (under Where it renders), or render this one on this computer.' : queuing() ? queueNote() : apiRoute() ? (state.setup.api_route?.ready_to_switch ? 'Ready. This video and the ones after it are made with Claude Code on your Claude plan; your old API route stops being used.' : 'Ready, on the old API route. Studio now makes every video with Claude Code on your Claude plan.') : 'Ready. Each Create starts a separate new project.';
    text('crw-readiness', message);
    const action = readinessAction();
    hide('crw-readiness-action', !action);
    if (action) text('crw-readiness-action', action.label);
    $('crw-readiness-action')?.classList.toggle('is-busy', !!state.claudeBusy);
    const status = $('crw-connection'); status.querySelector('span:last-of-type').textContent = ready ? 'Accounts connected' : 'Accounts need attention';
    status.querySelector('.crw-status-dot').className = `crw-status-dot ${ready ? 'is-ready' : 'is-warning'}`;
    cloudChoice();
  }
  // The queue (cr_queue): Create says Add to queue while Studio works, and what waits says its place or why it's held.
  function queuing() {
    const cloud = state.renderOn === 'cloud' && state.cloudInfo?.available && !cloudBlock();
    return !cloud && (state.busy || state.heldScope === 'all' && state.queue.some(q => q.state === 'held'));
  }
  function createLabel() {$('crw-create').textContent = cloudShort() ? 'Top up to render in the cloud' : queuing() ? 'Add to queue' : 'Create video';}
  function queueNote() {
    const waiting = state.queue.filter(q => q.state === 'queued').length, held = state.queue.filter(q => q.state === 'held');
    if (held.length && state.heldScope === 'all') return `The queue is on hold: ${state.heldReason || 'something every video needs stopped.'} A video you add now waits with them; Carry on starts them again.`;
    const making = state.queue.some(q => q.state === 'running') ? 'Studio is making a video' : 'Studio is busy';
    return `${making}${waiting ? ` and ${waiting} more ${waiting === 1 ? 'is' : 'are'} waiting` : ''}. Add to queue: this one starts when the ones before it finish, one at a time. You don't need to stay.`;
  }
  function placeText(job) {
    if (job.state === 'held') return 'On hold';
    if (job.state !== 'queued' || !Number.isFinite(job.ahead)) return '';
    return job.ahead === 0 ? 'Starting next' : job.ahead === 1 ? 'Next in line' : `${job.ahead} videos before it`;
  }
  function showPage(name, persist = true) {
    state.page = ['create','projects','styles'].includes(name) ? name : 'create';
    if(state.page!=='projects')for(const player of all('.crw-video-preview'))player.pause();
    for (const p of ['create','projects','styles']) hide(`crw-page-${p}`, p !== state.page);
    for (const button of all('.crw-nav [data-nav]')) {const active = button.dataset.nav === state.page; button.classList.toggle('is-active', active); active ? button.setAttribute('aria-current','page') : button.removeAttribute('aria-current');}
    text('crw-page-name', {create:'Create video',projects:'Your projects',styles:'Style library'}[state.page]);
    if (persist) history.replaceState(null,'',`${location.pathname}${location.search}#${state.page}`);
    if (state.page === 'projects') {renderProjects(); cloudPanel(); claudeOverall();} if (state.page === 'styles') renderStyles();
    if (state.page !== 'create') loadTrash();
    $('crw-main').focus({preventScroll:true});
  }
  function inspect(recipe, reveal = false) {
    state.inspected = recipe; text('crw-detail-name', recipe.label); text('crw-detail-description',recipe.description || recipe.tagline);
    recipePreview($('crw-detail-art'),recipe);
    // the opened recipe plays its clip by itself (a tap on a phone), unless the computer asks for less motion
    {const clip = recipeClip($('crw-detail-art').parentElement, recipe); if (clip && !calmMotion() && $('crw-gallery').open) clip.cr(true);}
    text('crw-detail-family', recipe.family || 'Visual recipe'); tags('crw-detail-tags', recipe.capabilities);
    text('crw-detail-policy',recipe.visual_policy_label || ''); hide('crw-detail-policy',!recipe.visual_policy_label);
    $('crw-detail-points').replaceChildren(...(recipe.capabilities || []).map(v => el('li','',v)));
    const sample = $('crw-detail-preview'); sample.href = recipe.preview_video_url || '#'; sample.hidden = !recipe.preview_video_url; $('crw-detail-use').disabled = false;
    for (const card of all('#crw-gallery-grid .crw-recipe-card')) card.classList.toggle('is-selected', card.dataset.recipe === identity(recipe));
    if (reveal && matchMedia('(max-width:700px)').matches && $('crw-gallery').open) $('crw-gallery-detail').scrollIntoView({behavior:'smooth',block:'start'});
  }
  function recipePreview(img,recipe) {
    const parent=img.parentElement;let label=parent.querySelector('[data-preview-state]') || parent.querySelector('span');
    if(!label){label=el('span','crw-art-caption');parent.append(label);}
    label.dataset.previewState='1';label.textContent=recipe.preview_available ? (recipe.preview_label||'Video screenshot') : 'No video preview yet';
    img.hidden=!recipe.preview_available;img.alt=`${recipe.label} · ${recipe.preview_label||'Video screenshot'}`;
    parent.classList.toggle('crw-preview-unavailable',!recipe.preview_available);
    if(recipe.preview_available && recipe.preview_url) {
      img.onload=()=>{img.hidden=false;parent.classList.remove('crw-preview-unavailable');};
      img.onerror=()=>{img.hidden=true;parent.classList.add('crw-preview-unavailable');label.textContent='Video preview unavailable';};
      img.src=recipe.preview_url;
    } else {img.removeAttribute('src');img.onload=null;img.onerror=null;}
  }
  // A few moving seconds of a recipe (cr_recipe_clips; Swapnil, 2026-10-29: judge a style by how it moves, not by a
  // picture): our loop of a ready-made recipe, or seconds start..end of the creator's own video in it. Nothing loads
  // until it plays (preload none); a clip that can't load leaves the picture. play(true) starts it, play(false) stops.
  function recipeClip(parent, recipe) {
    const clip = recipe?.preview_clip, old = parent.querySelector('.crw-recipe-clip');
    if (old && clip?.url && old.dataset.clip === clip.url) return old;     // the same recipe again: keep what loaded
    old?.remove(); if (!clip?.url) return null;
    const v = el('video', 'crw-recipe-clip'); v.muted = true; v.defaultMuted = true; v.playsInline = true; v.preload = 'none';
    v.dataset.clip = clip.url; v.setAttribute('muted', ''); v.setAttribute('aria-hidden', 'true'); v.tabIndex = -1; v.disablePictureInPicture = true;
    let start = Number(clip.start) || 0, end = Number(clip.end) || 0;
    v.loop = !end;
    v.addEventListener('loadedmetadata', () => {if (end && v.duration && v.duration < end + 1) {start = 0; end = 0; v.loop = true;} if (start) v.currentTime = start;});
    v.addEventListener('timeupdate', () => {if (end && v.currentTime >= end) v.currentTime = start;});
    v.addEventListener('ended', () => {if (end) {v.currentTime = start; v.play().catch(() => {});}});
    v.addEventListener('playing', () => v.classList.add('is-playing'));
    v.addEventListener('error', () => v.remove());
    parent.append(v);
    v.cr = (on) => {
      if (!v.isConnected) return;
      if (!on) {v.pause(); v.classList.remove('is-playing'); return;}
      if (!v.getAttribute('src')) v.src = clip.url;
      v.play().catch(() => {});
    };
    return v;
  }
  // no clip plays by itself when the computer asks for less motion or the connection for less data (Save-Data); a
  // hover or focus still plays one
  const calmMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches || navigator.connection?.saveData === true;
  function recipeCard(recipe, action) {
    const b = el('button','crw-recipe-card'); b.type = 'button'; b.dataset.recipe = identity(recipe); b.setAttribute('aria-label', `Explore ${recipe.label}`);
    const art = el('div','crw-card-art'); const img = el('img'); img.loading='lazy';art.append(img);recipePreview(img,recipe);
    const clip = recipeClip(art, recipe);
    if (clip) {for (const [type, on] of [['mouseenter', true], ['focus', true], ['mouseleave', false], ['blur', false]]) b.addEventListener(type, () => clip.cr(on));}
    const body = el('div','crw-card-body'); body.append(el('small','crw-card-meta',recipe.family || 'Your style'),el('h3','',recipe.label),el('p','crw-card-description',recipe.description || recipe.tagline || ''));
    b.append(art,body); b.addEventListener('click',()=>action(recipe)); return b;
  }
  function gallery() {
    { const tab = document.querySelector('[data-family="shorts"]'); if (tab) tab.hidden = !rows().some(isShort); }   // private recipes: no tab without them
    const query = $('crw-gallery-search').value.trim().toLowerCase();
    const recipes = rows().filter(r => (state.family === 'all' || (state.family === 'custom' ? r.custom : familyKey(r.family) === state.family)) && [r.label,r.description,...(r.capabilities || [])].join(' ').toLowerCase().includes(query));
    // My styles also shows the styles still being studied or stopped (a closed Studio), never an empty tab for them
    const studies = state.family === 'custom' && !query ? unfinishedStudies() : [];
    $('crw-gallery-grid').replaceChildren(...recipes.map(r => recipeCard(r, selected=>inspect(selected,true))), ...studies.map(studyCard)); text('crw-gallery-count', `${recipes.length} ${recipes.length === 1 ? 'recipe' : 'recipes'}${studies.length ? ` · ${studies.length} style ${studies.length === 1 ? 'study' : 'studies'} not finished` : ''}`); hide('crw-gallery-empty',!!(recipes.length || studies.length)); hide('crw-gallery-detail',!recipes.length);
    if (state.inspected && recipes.includes(state.inspected)) inspect(state.inspected); else if (recipes[0]) inspect(recipes[0]);
  }
  function detailClip() {return $('crw-detail-art').parentElement.querySelector('.crw-recipe-clip');}
  function openGallery() {gallery(); $('crw-gallery').showModal(); $('crw-gallery-search').focus(); if (!calmMotion()) detailClip()?.cr(true);}
  function renderAllowance() {
    const box = $('crw-clone-allowance'); if (!box) return;
    const clones = state.setup?.account?.style_clones; box.replaceChildren();
    if (!clones) {box.hidden = true; return;}
    const used = Number(clones.used || 0), limit = clones.limit;
    const label = el('span','crw-clone-count', limit == null ? `${used} style${used === 1 ? '' : 's'} cloned · unlimited on your plan` : `${used} of ${limit} style clones used on your plan`);
    box.append(label);
    // the plan's clones used, never a study's progress (JamesElyse20 read a third-full bar as a study a third done):
    // said in words beside it and to screen readers; a study's own progress is on its card below
    if (limit != null) {const bar = el('span','crw-clone-bar'); const fill = el('span'); fill.style.width = `${Math.min(100, limit ? used / limit * 100 : 100)}%`; bar.append(fill);
      const said = `${used} of ${limit} style clones used on your plan (not a study's progress)`; bar.title = said; bar.setAttribute('role','img'); bar.setAttribute('aria-label', said); box.append(bar);}
    if (clones.upgrade_label && limit != null && used >= limit) {const a = el('a','crw-inline-link',`Upgrade to ${clones.upgrade_label} to clone more ↗`); a.href = clones.upgrade_url || 'https://channelrecipe.com/app#billing'; a.target = '_blank'; a.rel = 'noopener'; box.append(a);}
    box.hidden = false;
  }
  function renderStyles() {
    renderAllowance();
    const customs = rows().filter(r => r.custom); const target = $('crw-styles-list'); target.replaceChildren();
    for (const recipe of customs) {
      const card = recipeCard(recipe,r => {selectRecipe(r); showPage('create');});
      if (!/^cr_clone_[a-z0-9_-]{1,40}$/.test(recipe.name || '')) {target.append(card); continue;}     // only styles you cloned
      // a learned style can be edited (name, creative direction, Create's options), studied again, or deleted
      const item = el('div','crw-style-item'), actions = el('div','crw-style-actions');
      const edit = el('a','crw-inline-link','Edit or study again'); edit.href = `/cr-style-clone?edit=${encoded(recipe.name)}`;
      const del = el('button','crw-text-button crw-delete-button','Delete style'); del.type = 'button';
      del.setAttribute('aria-label', `Delete ${recipe.label}`); del.addEventListener('click', () => openDelete('style', recipe.name));
      if (recipe.improve_study) {           // written in code: one change in your words, on its study's page
        const better = el('a','crw-inline-link','Improve this style'); better.href = `/cr-style-clone?operation=${encoded(recipe.improve_study)}#improve`;
        actions.append(better);
      }
      actions.append(edit, del); item.append(card, actions); target.append(item);
    }
    // a finished study is already a saved style above; only studies still running or stopped are listed here, and
    // "No styles of your own yet" is said only when there are none of those either
    const studies = unfinishedStudies();
    hide('crw-styles-empty',!!(customs.length || studies.length || state.otherStudies));
    if (studies.length) {
      const heading = el('h3','crw-library-subheading','Style studies'); target.append(heading);
      for (const study of studies) target.append(studyCard(study));
    }
    if (state.otherStudies) target.append(el('p','crw-study-other',`${state.otherStudies} style ${state.otherStudies === 1 ? 'study was' : 'studies were'} started with another ChannelRecipe connection. Connect that account in setup to see ${state.otherStudies === 1 ? 'it' : 'them'}.`));
  }
  const unfinishedStudies = () => state.studies.filter(study => study.state !== 'done');
  // a style study that isn't a saved style yet, as a card: still studying (with its own progress), or stopped and why
  function studyCard(study) {
    const a = el('a','crw-study-card'); a.href = study.link;
    const kind = study.state === 'running' ? 'running' : ['pending','validated'].includes(study.state) ? 'done' : 'stopped';
    const pct = Number.isFinite(study.percent) ? ` ${Math.round(study.percent)}%` : '';
    const said = study.state === 'running' ? `Studying the channel…${pct}`
      : study.state === 'pending' ? 'Saved. Open to finish saving it'
      : study.state === 'validated' ? 'Finished. Open to save the style'
      : study.state === 'prepared' ? 'Approved, not started. Open to start it'
      : study.can_save_completed ? `Stopped${study.studio_closed ? ': Studio was closed' : ''}. Open to save the finished style`
      : study.studio_closed ? 'Stopped: Studio was closed. Study again'
      : study.can_study_again ? 'Stopped. Study again' : 'Stopped. Open to review';
    a.append(el('strong','',study.label || study.title),el('span',`crw-study-state is-${kind}`,said));
    if (study.state === 'running') a.append(el('small','crw-study-note','Keep the ChannelRecipe launcher window open until it finishes.'));
    return a;
  }
  const phaseCopy = line => {
    const v = String(line || ''); if (/DONE|published:/i.test(v)) return 'Finishing your video';
    const watching = /YouTube: watched (\d+) of (\d+) videos/.exec(v); if (watching) return `Watching YouTube clips (${watching[1]} of ${watching[2]})`;
    if (/ffmpeg|final render|concat|mux/i.test(v)) return 'Rendering the film'; if (/review|critique|verify|repair/i.test(v)) return 'Reviewing visuals';
    if (/subtitles|whisper|timing narration/i.test(v)) return 'Timing narration and captions'; if (/voice|tts|narration/i.test(v)) return 'Creating narration';
    if (/design|scene|graphic|image|motion|kit/i.test(v)) return 'Building visual scenes'; if (/script|fact check/i.test(v)) return 'Writing and checking the story'; return 'Preparing the project';
  };
  // The step the studio is on now, read from the job's last log line: a short heading, plus a line that says what is
  // really happening (a 3D review round can take half an hour, and "Reviewing visuals" alone told customers nothing)
  const phaseInfo = line => {
    const raw = String(line || '').trim(), said = raw.replace(/^3D:\s*/,''), threed = raw !== said;
    let m;
    if (threed && (m = said.match(/^review (\d+)\/(\d+) [—-] Claude is looking at (\d+) stills of (\d+) scenes/)))
      return {phase:`3D review, round ${m[1]} of ${m[2]}`,detail:`Claude is checking ${m[3]} stills of ${m[4]} scenes and fixing what looks wrong. A round often takes 15 to 30 minutes and uses your Claude plan.`};
    if (threed && (m = said.match(/^review (\d+)\/(\d+) [—-] (\d+) of (\d+) scenes fixed/)))
      return {phase:`3D review, round ${m[1]} of ${m[2]}`,detail:`${m[3]} of ${m[4]} scenes fixed in this round.`};
    if (threed && (m = said.match(/^previews [—-] round (\d+)\/(\d+), (\d+) scenes/)))
      return {phase:`3D previews, round ${m[1]} of ${m[2]}`,detail:`Rendering quick stills of ${m[3]} scenes for Claude to check.`};
    if (threed && /^repair/.test(said)) return {phase:'Fixing empty 3D shots',detail:said.slice(0,160)};
    if (threed && /^checking the last fixes/.test(said)) return {phase:'Checking the last 3D fixes',detail:said.slice(0,160)};
    return {phase:phaseCopy(raw),detail:raw.slice(0,160)};
  };
  function statusBadge(value) {const kind = value === 'done' ? 'done' : ['running','queued'].includes(value) ? 'running' : 'stopped'; return el('span',`crw-status-badge is-${kind}`,{done:'Ready',running:'In production',queued:'Queued',held:'On hold',cancelled:'Cancelled',error:'Needs review',failed:'Needs review'}[value] || 'Saved');}
  function combinedProjects() {
    // stopped videos saved on disk first, so a live or finished entry for the same folder wins
    const map = new Map((state.stopped || []).map(j => [j.slug,{...j}]));
    // a video stopped on its presenter has its film on disk but isn't finished: it stays stopped, with its choices
    for (const j of state.jobs) map.set(j.slug,map.get(j.slug)?.stopped_on ? {...j,...map.get(j.slug)} : {...j,state:'done',hasVideo:true});
    for (const q of state.queue) map.set(q.slug,{...(map.get(q.slug) || {}),...q});
    return [...map.values()];
  }
  function projectCard(job) {
    const card=el('article','crw-project-card');card.dataset.slug=job.slug;
    const r=findRecipe(job.style);const media=el('div','crw-card-art');
    if(job.hasVideo) {
      const video=el('video','crw-video-preview');video.controls=false;video.playsInline=true;video.preload='none';
      video.dataset.previewPoster=`/cr-workspace/preview/project/${encoded(job.slug)}.jpg`;video.src=`/f/video/${encoded(job.slug)}`;
      video.setAttribute('aria-label',job.title||'Video project');
      const play=el('button','crw-preview-play','▶');play.type='button';play.setAttribute('aria-label',`Play ${job.title||'video'}`);
      play.addEventListener('click',()=>{for(const other of all('.crw-video-preview'))if(other!==video)other.pause();video.play().catch(()=>toast('The video could not start. Open its saved output or check your launcher.'));});
      video.addEventListener('play',()=>{for(const other of all('.crw-video-preview'))if(other!==video)other.pause();video.controls=true;play.hidden=true;});video.addEventListener('pause',()=>{play.hidden=false;});video.addEventListener('ended',()=>{video.controls=false;play.hidden=false;});
      media.append(video,play);
      posterObserver?.observe(video);
    } else {media.classList.add('crw-preview-unavailable');media.append(el('span','', job.state==='queued'?'Waiting in the queue':job.state==='held'?'On hold in the queue':job.state==='running'?'Video is in production':'No finished video yet'));}
    const body=el('div','crw-card-body');const place=placeText(job);body.append(statusBadge(job.state),el('h3','',job.title||'Untitled video'),el('p','crw-card-meta',`${r?.label||'Video project'}${place?' · '+place:''}${job.mtime?' · '+date(job.mtime):''}`));
    if(job.state==='held'&&job.reason)body.append(el('p','crw-card-held',job.reason));
    const actions=el('div','crw-card-actions');const open=el('button','crw-secondary-button',job.hasVideo?'Video & exports':['running','queued','held'].includes(job.state)?'View progress':'Review issue');open.type='button';open.addEventListener('click',()=>job.hasVideo?openOutput(job):openProgress(job));actions.append(open);
    if(!['running','queued','held'].includes(job.state)){const del=el('button','crw-text-button crw-delete-button','Delete');del.type='button';del.setAttribute('aria-label',`Delete ${job.title||'this video'}`);del.addEventListener('click',()=>openDelete('video',job.slug));actions.append(del);}
    body.append(actions);card.append(media,body);return card;
  }
  function renderProjects() {
    const projects=combinedProjects().filter(j=>state.projectFilter==='all'||(state.projectFilter==='done'?j.state==='done':state.projectFilter==='active'?['running','queued','held'].includes(j.state):!['running','queued','held','done'].includes(j.state)));
    const target=$('crw-projects-list');const wanted=new Set(projects.map(j=>j.slug));
    const available=new Set(combinedProjects().map(j=>j.slug));for(const [slug,cached] of state.projectNodes)if(!available.has(slug)){discardProject(cached);state.projectNodes.delete(slug);}
    for(const node of [...target.children])if(!wanted.has(node.dataset.slug)){node.querySelector('video')?.pause();node.remove();}
    projects.forEach((job,index)=>{
      const fingerprint=JSON.stringify([job.state,job.title,job.style,job.mtime,job.hasVideo,job.editable,placeText(job),job.reason||'']);let saved=state.projectNodes.get(job.slug);
      if(!saved||saved.fingerprint!==fingerprint){discardProject(saved);saved={fingerprint,node:projectCard(job)};state.projectNodes.set(job.slug,saved);}
      if(target.children[index]!==saved.node)target.insertBefore(saved.node,target.children[index]||null);
    });
    hide('crw-projects-empty',!!projects.length);text('crw-project-count',combinedProjects().length);hide('crw-project-count',!combinedProjects().length);
    requestAnimationFrame(visiblePosters);
  }
  // Claude used by Studio across every video (Swapnil, 2026-10-29: "per project & overall"): today, the last 7 days,
  // all time and by video, from Studio's own counts. Claude Code never says what's left of a plan, so no percentage.
  async function claudeOverall() {
    let d; try {d = await api('/cr-workspace/claude-use');} catch (_) {hide('crw-claude-overall', true); return;}
    if (!d || !d.all || !d.all.calls) {hide('crw-claude-overall', true); return;}
    const words = t => !t.calls ? 'No Claude calls' : `${t.calls} call${t.calls === 1 ? '' : 's'}` + (t.timed ? ` · about ${Math.max(1, t.minutes)} min` : '') + (t.tokens_counted ? ` · ${shortCount(t.tokens_in + t.tokens_out)} tokens` + (t.tokens_counted < t.calls ? ` (reported for ${t.tokens_counted} of ${t.calls} calls)` : '') : '');
    text('crw-claude-overall-line', `Today ${words(d.today).toLowerCase()} · all time ${words(d.all).toLowerCase()}`);
    $('crw-claude-overall-stats').replaceChildren(...[['Today', d.today], ['Last 7 days', d.week], ['All time', d.all]].map(([name, t]) => {const box = el('div'); box.append(el('strong', '', name), el('span', '', words(t))); return box;}));
    $('crw-claude-overall-videos').replaceChildren(...(d.videos || []).slice(0, 10).map(v => {const li = el('li', '', v.title || 'A video'); li.append(' ', el('small', '', words(v))); return li;}));
    text('crw-claude-overall-note', d.note || ''); hide('crw-claude-overall', false);
  }
  function shortCount(n) {return n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}K` : String(n);}
  async function openProgress(job) {
    state.openJob = job.slug; showPage('projects'); hide('crw-progress',false); text('crw-progress-title',job.title || 'Your project');
    $('crw-progress-actions').replaceChildren(); await refreshProgress(); $('crw-progress').scrollIntoView({behavior:'smooth',block:'start'});
  }
  async function refreshProgress() {
    if (!state.openJob) return;
    try {
      let data;
      try {data = await api(`/api/status/${encoded(state.openJob)}`);}
      catch (e) {
        // A video that stopped before Studio last restarted: its log is gone, its saved work and Resume are not
        if (!(state.stopped || []).some(j => j.slug === state.openJob)) throw e;
        data = {done: true, state: 'error', lines: [], error: 'This video stopped before Studio last restarted. Its saved work is kept: press Resume saved project to carry on from where it stopped.'};
      }
      const lines = data.lines || [];
      const last = lines[lines.length-1] || '';
      const inLine = state.queue.find(q=>q.slug===state.openJob && ['queued','held'].includes(q.state));
      const place = inLine ? placeText(inLine) : '';
      const now = inLine?.state === 'held' || data.state === 'held' ? {phase:'On hold in the queue',detail:inLine?.reason || ''}
        : data.state === 'queued' ? {phase:'Waiting in the queue',detail:`${place ? place + '. ' : ''}It starts by itself; Studio makes one video at a time.`} : phaseInfo(last);
      text('crw-progress-phase', data.done ? (data.state === 'done' ? 'Ready to watch' : 'This project stopped') : now.phase);
      text('crw-progress-detail', data.done ? '' : now.detail); hide('crw-progress-detail', data.done || !now.detail);
      const queued = state.queue.find(q=>q.slug===state.openJob); text('crw-progress-time',data.elapsed != null ? elapsed(data.elapsed) : queued?.elapsed != null ? elapsed(queued.elapsed) : '');
      const bar = $('crw-progress-bar'); const percent = data.done && data.state === 'done' ? 100 : Number.isFinite(data.progress) ? Math.max(0,Math.min(100,data.progress*100)) : null;
      bar.parentElement.hidden = percent === null; if (percent !== null) {bar.style.width = `${percent}%`; bar.parentElement.setAttribute('role','progressbar'); bar.parentElement.setAttribute('aria-valuemin','0'); bar.parentElement.setAttribute('aria-valuemax','100'); bar.parentElement.setAttribute('aria-valuenow',String(Math.round(percent)));}
      const stats=$('crw-render-stats');
      stats.replaceChildren();stats.hidden=true;
      if(data.threed && !data.done) {
        try {const rendered=await api(`/cr-workspace/render/${encoded(state.openJob)}`);
          for(const scene of rendered.scenes||[]) {const frames=Number(scene.frames_done||0), seconds=Number(scene.elapsed_seconds||0);const compiling=scene.stage==='compile' && scene.state==='running';
            const label=compiling?'Claude is writing scene code':scene.stage==='export' && scene.state==='running'?'Exporting scene':scene.state==='complete'?'Scene rendered':scene.state==='failed'?'Scene stopped':'Rendering scene';
            stats.append(el('div','',`${scene.scene_id} · ${label}${compiling?'':` · ${frames}${scene.total_frames?' / '+scene.total_frames:''} frames · ${seconds.toFixed(1)}s${frames&&seconds?' · '+(frames/seconds).toFixed(1)+' frames/sec':''}`}`));
          } stats.hidden=!stats.childElementCount;
        } catch(_) {/* Overall job progress remains available if GPU metrics are missing. */}
      }
      text('crw-progress-log',lines.join('\n')); text('crw-progress-label', data.state === 'done' ? 'READY' : data.done ? 'STOPPED' : 'IN PRODUCTION');
      text('crw-progress-note',data.error || (data.state === 'done' ? 'Your video is ready. Open it to watch, download or change it.' : data.done ? 'Saved work remains with this project. Starting another video creates a fresh attempt.' : 'Your studio is working. Completed steps and elapsed time come from the live job.'));
      // What this video has used of Claude so far, from Studio's own records (never a plan's quota: Claude Code
      // doesn't say what is left), and a 3D review's round and calls left (Swapnil, 2026-10-29)
      try {const use = await api(`/cr-workspace/claude-use/${encoded(state.openJob)}`); text('crw-claude-use', use.line || ''); hide('crw-claude-use', !use.line);}
      catch (_) {hide('crw-claude-use', true);}
      const cancel = data.cr_cancel || {}; $('crw-progress-cancel').disabled = cancel.can_cancel !== true; hide('crw-progress-cancel',cancel.can_cancel !== true); $('crw-progress-cancel').dataset.run = cancel.run_id || '';
      if (data.done && !$('crw-progress-actions').childElementCount) {
        const another = el('button','crw-secondary-button','Create another video'); another.type='button'; another.addEventListener('click',()=>showPage('create')); $('crw-progress-actions').append(another);
        if (data.state === 'done') {const open = el('button','crw-primary-button','Open video');open.type='button';open.addEventListener('click',()=>openOutput({slug:state.openJob,title:$('crw-progress-title').textContent,editable:true}));$('crw-progress-actions').append(open);}
        else {
          const saved = await api(`/cr-workspace/project/${encoded(state.openJob)}`);
          if (saved.available_for_resume) {const resume=el('button','crw-text-button crw-resume-saved','Resume saved project'); resume.type='button'; resume.addEventListener('click',async()=>{resume.disabled=true;try{await api('/cr-submit-project',{method:'POST',body:{project_id:saved.project_id}});toast('Saved project submitted. Completed assets will be reused.');await refreshActivity();}catch(e){text('crw-progress-note',e.message);}finally{resume.disabled=false;}});$('crw-progress-actions').append(resume);}
          if (saved.available_for_resume) {try {const voice=await api(`/cr-workspace/voice/${encoded(state.openJob)}`); if ((voice.stopped_on_voice || /narration (task|service)/i.test(data.error || '')) && !voice.has_voice) voiceChoices(voice, saved);} catch (_) {/* Resume stays available */}}
          if (saved.available_for_resume) {try {const presenter=await api(`/cr-workspace/presenter-choice/${encoded(state.openJob)}`); if (presenter.stopped_on_presenter) presenterChoices(presenter, saved);} catch (_) {/* Resume stays available */}}
          if (saved.available_for_resume) {try {const rec=await api(`/cr-workspace/recovery/${encoded(state.openJob)}`); if (rec.needs_approval || rec.threed_finish?.chosen || (rec.fix_first||[]).length || (rec.do_first||[]).length || rec.auto?.safe || (rec.carry_on_after_reset && rec.reset_label)) recoveryChoices(rec);} catch (_) {/* Resume stays available */}}
        }
      }
    } catch (e) {text('crw-progress-note',e.message);}
  }
  // A video whose voice stopped: voice it another way, this video only (Gemini through Kie, the creator's own
  // ElevenLabs account, or their own recording), then carry on from where it stopped.
  function voiceChoices(voice, saved) {
    const slug = state.openJob, box = el('div', 'crw-voice-choices');
    box.append(el('p', 'crw-voice-title', 'Voice it another way'));
    const why = voice.failed && voice.failed.label ? `${voice.failed.label} couldn't record this video's voice${voice.failed.reason ? ` ("${voice.failed.reason}")` : ''}.` : "This video's voice couldn't be recorded.";
    box.append(el('p', 'crw-field-help', `${why} Pick how to carry on. Everything already made is kept.`));
    const resumeWith = async (body, button) => {
      button.disabled = true;
      try {
        await api(`/cr-workspace/voice/${encoded(slug)}`, {method: 'POST', body});
        await api('/cr-submit-project', {method: 'POST', body: {project_id: saved.project_id}});
        toast('Carrying on with the new voice. Completed work is reused.'); await refreshActivity();
      } catch (e) {text('crw-progress-note', e.message);} finally {button.disabled = false;}
    };
    for (const choice of voice.choices || []) {
      const row = el('div', 'crw-voice-choice'), button = el('button', choice.id === voice.current ? 'crw-primary-button' : 'crw-secondary-button', choice.label);
      button.type = 'button'; button.disabled = !choice.ready; row.append(button, el('span', 'crw-field-help', choice.note));
      if (!choice.ready && choice.setup) {const link = el('a', 'crw-text-button', 'Open Setup'); link.href = choice.setup; row.append(link);}
      if (choice.id === 'own') {
        const file = el('input'); file.type = 'file'; file.accept = 'audio/*,video/*'; file.hidden = true;
        const read = el('details', 'crw-voice-script'), summary = el('summary', '', 'Show the script to read'), words = el('pre', '', voice.script || 'The script is not saved yet.');
        read.append(summary, words);
        button.addEventListener('click', () => file.click());
        file.addEventListener('change', async () => {
          if (!file.files.length) return; button.disabled = true; text('crw-progress-note', 'Uploading your recording…');
          try {const form = new FormData(); form.append('file', file.files[0]); const up = await api('/api/voiceover', {method: 'POST', body: form});
            await resumeWith({choice: 'own', recording: up.voiceover.id}, button);
          } catch (e) {text('crw-progress-note', e.message);} finally {button.disabled = false; file.value = '';}
        });
        row.append(file); box.append(row, read); continue;
      }
      button.addEventListener('click', () => resumeWith({choice: choice.id}, button));
      box.append(row);
    }
    $('crw-progress-actions').append(box);
  }
  // A video that stopped on a Claude step or a paid media task (cr_recover): what stopped it, what trying again may
  // cost, and one yes that allows exactly those attempts and carries it on. Nothing runs again without it.
  function recoveryChoices(rec) {
    const slug = state.openJob, box = el('div', 'crw-voice-choices crw-recovery');
    const plain = $('crw-progress-actions').querySelector('.crw-resume-saved');
    box.append(el('p', 'crw-voice-title', rec.needs_approval ? 'Try the stopped steps again?' : 'Why this video stopped'));
    const list = el('ul', 'crw-recovery-list');
    // one bullet per kind of stopped step with its count ("3D picture review, round 1: 3 calls stopped at your Claude
    // plan's limit."), its cost note once; never the same sentence once per call
    if (rec.groups) for (const g of rec.groups) list.append(el('li', '', `${g.line}${g.spent_note ? ' ' + g.spent_note : ''}`));
    else for (const s of rec.claude_stages || []) list.append(el('li', '', `${s.step.charAt(0).toUpperCase()}${s.step.slice(1)}: ${s.reason} ${s.spent_note}${s.reset_label ? ` Claude said your usage resets at ${s.reset_label}.` : ''}`));
    for (const m of rec.media || []) list.append(el('li', '', m.reason));
    if (list.childElementCount) box.append(list);
    if (rec.usage_line && !/press Try again and carry on/.test($('crw-progress-note').textContent)) box.append(el('p', 'crw-field-help crw-recovery-usage', rec.usage_line.replace(/^[^.]*\.\s*/, '')));
    for (const f of [...new Set([...(rec.fix_first || []), ...(rec.do_first || [])])]) box.append(el('p', 'crw-field-help crw-recovery-fix', f));
    if (rec.auto?.safe) box.append(el('p', 'crw-field-help', `Studio carries this on by itself in a minute or so (${rec.auto.why}). Everything already made is reused.`));
    if ((rec.claude_stages || []).some(s => s.error_code === 'usage_limit')) {
      // 136: on by default; one switch per video (keep Studio open: it carries on only while running)
      const row = el('p', 'crw-field-help crw-carry-on-note'), sw = el('button', 'crw-text-button'); sw.type = 'button';
      const said = rec.carry_on_after_reset
        ? `Studio carries it on by itself ${rec.reset_label && !rec.reset_passed ? `after ${rec.reset_label}` : 'once Claude’s usage resets'}. Keep Studio open. `
        : 'Studio waits for you to carry it on. ';
      sw.textContent = rec.carry_on_after_reset ? 'Don’t carry on by itself' : 'Carry on by itself after the reset';
      sw.addEventListener('click', async () => {sw.disabled = true;
        try {const r = await api(`/cr-workspace/carry-on/${encoded(state.openJob)}`, {method: 'POST', body: {on: !rec.carry_on_after_reset}}); toast(r.carry_on_after_reset ? 'It carries on by itself after the reset.' : 'It waits for you.'); box.remove(); if (r.recovery) recoveryChoices(r.recovery);}
        catch (e) {toast(e.message); sw.disabled = false;}});
      row.append(document.createTextNode(said), sw); box.append(row);
    }
    if (rec.needs_approval) {
      if (plain) plain.hidden = true;             // a plain Resume would stop at the same step again
      if (/Resume saved project/.test($('crw-progress-note').textContent)) text('crw-progress-note', 'Its saved work is kept. Below: what stopped it, and how to carry it on.');
      const claude = (rec.claude_stages || []).some(s => s.needs_approval), money = (rec.media || []).some(m => m.needs_approval && m.pays_twice);
      const label = el('label', 'crw-inline-check crw-recovery-ok'), check = el('input'); check.type = 'checkbox';
      label.append(check, document.createTextNode(` I understand: trying again ${claude ? 'uses more of my Claude usage' : ''}${claude && money ? ' and ' : ''}${money ? 'can pay twice for a task that may already have been charged' : claude ? '' : 'sends it again'}. Everything else already made is reused.`));
      box.append(label);
      const ahead = !!rec.reset_label && !rec.reset_passed, row = el('div', 'crw-voice-choice');
      const go = el('button', 'crw-primary-button', ahead ? 'Try now: I added Claude usage' : 'Try again and carry on'); go.type = 'button'; go.disabled = true;
      const later = ahead ? el('button', 'crw-secondary-button', `Carry on by itself after ${rec.reset_label}`) : null;
      if (later) {later.type = 'button'; later.disabled = true;}
      check.addEventListener('change', () => {go.disabled = !check.checked; if (later) later.disabled = !check.checked;});
      const send = async (body, button) => {
        button.disabled = true;
        try {
          const r = await api(`/cr-workspace/recovery/${encoded(slug)}`, {method: 'POST', body: {acknowledge_costs: true, key: rec.key, ...body}});
          toast(r.message || 'Carrying on. Everything already made is reused.'); $('crw-progress-actions').replaceChildren(); await refreshActivity();
        } catch (e) {text('crw-progress-note', e.message); button.disabled = !check.checked;}
      };
      go.addEventListener('click', () => send(ahead ? {added_usage: true} : {}, go));
      if (later) later.addEventListener('click', () => send({when: 'after_reset'}, later));
      row.append(go); if (later) row.append(later); box.append(row);
    }
    // A 3D video stopped in its picture review (Swapnil, Claude Pro, 2026-10-30): finish with the review so far, for
    // this video only. The shots Claude hasn't checked go to the final render as they are (cr_threed_resume).
    const fin = rec.threed_finish || {};
    if (fin.chosen) box.append(el('p', 'crw-field-help', 'You chose to finish with the 3D review so far. Resume carries it on to the final render.'));
    else if (fin.available) {
      const row = el('div', 'crw-voice-choice'), button = el('button', 'crw-secondary-button', 'Finish with the review so far');
      button.type = 'button'; row.append(button, el('span', 'crw-field-help', fin.note || ''));
      button.addEventListener('click', async () => {
        button.disabled = true;
        try {
          await api(`/cr-workspace/threed-finish/${encoded(slug)}`, {method: 'POST', body: {finish: true}});
          try {
            const r = await api(`/cr-workspace/recovery/${encoded(slug)}`, {method: 'POST', body: {only_if_free: true}});
            toast(r.waiting ? 'It joins the queue and finishes with the review so far.' : 'Finishing with the 3D review so far. Everything already made is reused.');
            $('crw-progress-actions').replaceChildren(); await refreshActivity();
          } catch (e) {
            // another stopped step still needs a yes: the card shows what is left (otherwise Resume stays)
            if (e.details?.recovery) {$('crw-progress-actions').replaceChildren(); recoveryChoices(e.details.recovery);}
            else {text('crw-progress-note', `Saved: it finishes with the review so far. ${e.message}`); box.remove(); const plain = $('crw-progress-actions').querySelector('.crw-resume-saved'); if (plain) plain.hidden = false;}
          }
        } catch (e) {text('crw-progress-note', e.message); button.disabled = false;}
      });
      box.append(row);
    }
    $('crw-progress-actions').append(box);
  }
  // Create met a title that already stopped with its work saved: resuming reuses it; starting again pays again.
  async function resumeFirst(e, p) {
    const found = e.details.resume_first || [], others = e.details.others || [];
    const names = found.map(m => `“${m.title}”`).join(', ');
    if (confirm(`${names} stopped earlier with ${found.length === 1 ? 'its' : 'their'} work saved (script, voice, pictures). Carry ${found.length === 1 ? 'it' : 'them'} on from where ${found.length === 1 ? 'it' : 'they'} stopped? Everything already made is reused.\n\nOK: carry on. Cancel: other choices.`)) {
      for (const m of found) {
        // a free resume only: one that needs a yes (a stopped Claude step) waits for it in Projects
        try {const r = await api(`/cr-workspace/recovery/${encoded(m.slug)}`, {method: 'POST', body: {only_if_free: true}}); toast(r.waiting ? `“${m.title}” joins the queue and carries on in its turn. Completed work is reused.` : `Carrying on “${m.title}”. Completed work is reused.`);}
        catch (err) {error(`“${m.title}”: ${err.message}`); showPage('projects'); await refreshActivity(true); return;}
      }
      if (others.length) toast(`Carried on from saved work. Create the other title${others.length === 1 ? '' : 's'} on its own: ${others.join(', ')}.`);
      save(); showPage('projects'); await refreshActivity(true);
      const first = found[0]; if (first) await openProgress({slug: first.slug, title: first.title});
      return;
    }
    if (!confirm(`Start ${found.length === 1 ? 'it' : 'them'} again as brand-new video${found.length === 1 ? '' : 's'} instead? That pays again for every step, and the stopped ${found.length === 1 ? 'one stays' : 'ones stay'} in Projects.`)) return;
    const result = await api('/api/run', {method: 'POST', body: {...p, new_attempt: true}});
    save(); showPage('projects'); toast(['Your new video project has started.', ...(result.warnings || [])].join(' ')); await refreshActivity(true);
    const first = (result.queued || [])[0]; if (first) await openProgress(typeof first === 'string' ? {slug: first, title: p.title.split('\n')[0]} : first);
  }
  // Delete a finished or stopped video, or a learned style (thatguygab, 2026-10-25). Studio says what goes and what is
  // kept, then moves it into its trash (cr_trash): Undo, or Restore in Recently deleted for 30 days. Never at once.
  async function openDelete(kind, id) {
    state.deleting = {kind, id};
    text('crw-delete-title', kind === 'style' ? 'Delete this style?' : 'Delete this video?');
    text('crw-delete-name', ''); $('crw-delete-goes').replaceChildren(); $('crw-delete-kept').replaceChildren();
    text('crw-delete-note', 'Checking what goes…'); hide('crw-delete-error', true); $('crw-delete-confirm').disabled = true;
    if (!$('crw-delete').open) $('crw-delete').showModal();
    try {
      const plan = await api(`/cr-workspace/delete/${kind}/${encoded(id)}`);
      if (state.deleting?.id !== id) return;
      text('crw-delete-name', `“${plan.title}”`);
      $('crw-delete-goes').replaceChildren(...(plan.goes || []).map(v => el('li', '', v)));
      $('crw-delete-kept').replaceChildren(...(plan.kept || []).map(v => el('li', '', v)));
      text('crw-delete-note', `It waits in Studio’s trash for ${plan.keep_days || 30} days, then Studio empties it for good. Until then, Restore in Recently deleted puts it back.`);
      if (plan.blocked) {text('crw-delete-error', kind === 'video' ? `This video ${plan.blocked}` : plan.blocked); hide('crw-delete-error', false);}
      $('crw-delete-confirm').disabled = !!plan.blocked;
      if (!plan.blocked) $('crw-delete-cancel').focus();
    } catch (e) {text('crw-delete-note', ''); text('crw-delete-error', e.message); hide('crw-delete-error', false);}
  }
  // Windows can't move a file a page is still streaming: this page's players let go of the video before it moves
  function releaseVideo(slug) {
    const src = `/f/video/${encoded(slug)}`, released = [];
    for (const v of document.querySelectorAll('video')) {
      if ((v.getAttribute('src') || '').split('?')[0] !== src) continue;
      v.pause(); v.removeAttribute('src'); v.load(); released.push(v);
    }
    return () => {for (const v of released) v.src = src;};
  }
  async function confirmDelete() {
    const target = state.deleting, button = $('crw-delete-confirm'); if (!target) return; button.disabled = true;
    const putBack = target.kind === 'video' ? releaseVideo(target.id) : () => {};
    try {
      const done = await api(`/cr-workspace/delete/${target.kind}/${encoded(target.id)}`, {method: 'POST', body: {}});
      $('crw-delete').close();
      undoToast(`“${done.title}” is in Studio’s trash.`, done.trash_id);
      await afterTrashChange(target.kind);
    } catch (e) {putBack(); text('crw-delete-error', e.message); hide('crw-delete-error', false); button.disabled = false;}
  }
  function undoToast(message, entry) {
    const box = $('crw-toast'), undo = el('button', 'crw-inline-link crw-toast-undo', 'Undo'); undo.type = 'button';
    undo.addEventListener('click', () => restoreEntry(entry, undo));
    box.replaceChildren(el('span', '', message), undo); hide('crw-toast', false);
    clearTimeout(toast.timer); toast.timer = setTimeout(() => hide('crw-toast', true), 10000);
  }
  async function restoreEntry(id, button) {
    if (button) button.disabled = true;
    try {
      const back = await api(`/cr-workspace/trash/${encoded(id)}/restore`, {method: 'POST', body: {}});
      toast(`“${back.title}” is back ${back.kind === 'style' ? 'in your Style library' : 'in Projects'}.`);
      await afterTrashChange(back.kind);
    } catch (e) {toast(e.message); if (button) button.disabled = false;}
  }
  async function afterTrashChange(kind) {
    if (kind === 'style') {
      try {state.catalog = await api('/cr-workspace/catalog');} catch (_) {/* the next page load has it */}
      // a deleted style can't stay chosen on Create: its saved recipe file is gone
      if (state.selected && !findRecipe(identity(state.selected))) selectRecipe(findRecipe('documentary') || rows()[0]);
      if (state.page === 'styles') renderStyles();
    } else await refreshActivity(true);
    await loadTrash();
  }
  async function loadTrash() {
    try {state.trash = (await api('/cr-workspace/trash')).entries || [];} catch (_) {state.trash = state.trash || [];}
    for (const [id, kind] of [['crw-trash-videos', 'video'], ['crw-trash-styles', 'style']]) {
      const box = $(id); if (!box) continue;
      const mine = state.trash.filter(r => r.kind === kind);
      box.hidden = !mine.length; box.querySelector('[data-trash-count]').textContent = mine.length ? `(${mine.length})` : '';
      box.querySelector('.crw-trash-list').replaceChildren(...mine.map(r => {
        const row = el('div', 'crw-trash-row'), copy = el('div'), days = Number(r.days_left) || 0;
        copy.append(el('strong', '', r.name || 'Untitled'), el('span', 'crw-field-help', `Deleted ${date(r.deleted_at)} · emptied for good in ${days} day${days === 1 ? '' : 's'}`));
        const back = el('button', 'crw-secondary-button', 'Restore'); back.type = 'button'; back.setAttribute('aria-label', `Restore ${r.name || 'this item'}`);
        back.addEventListener('click', () => restoreEntry(r.id, back)); row.append(copy, back); return row;
      }));
    }
  }
  // A video whose presenter couldn't be made: its film is finished, so it can finish without the presenter, or try
  // the presenter again later. The choice is for this video only.
  function presenterChoices(presenter, saved) {
    const slug = state.openJob, box = el('div', 'crw-voice-choices');
    box.append(el('p', 'crw-voice-title', 'Finish without the presenter?'));
    const failed = presenter.failed || {};
    const why = `${failed.label || 'The presenter service'} couldn't make this video's presenter${failed.reason ? ` ("${failed.reason}")` : ''}.`;
    box.append(el('p', 'crw-field-help', `${why} The rest of the video is finished and saved. Pick how to carry on.`));
    for (const choice of presenter.choices || []) {
      const row = el('div', 'crw-voice-choice'), button = el('button', choice.id === 'skip' ? 'crw-primary-button' : 'crw-secondary-button', choice.label);
      button.type = 'button'; button.disabled = !choice.ready; row.append(button, el('span', 'crw-field-help', choice.note));
      button.addEventListener('click', async () => {
        // its last attempt got no clear answer: that task may have started, and trying again would pay for a second one
        if (choice.id === 'again' && failed.uncertain && !confirm(`${failed.label || 'The presenter service'} gave no clear answer to this video's last presenter attempt, so it may have started and been charged. Trying again pays for a second presenter if it did. Check that service's task log first. Try the presenter again anyway?`)) return;
        button.disabled = true;
        try {
          await api(`/cr-workspace/presenter-choice/${encoded(slug)}`, {method: 'POST', body: {choice: choice.id}});
          await api('/cr-submit-project', {method: 'POST', body: {project_id: saved.project_id}});
          toast(choice.id === 'skip' ? 'Finishing the video without its presenter.' : 'Trying the presenter again. Everything else is reused.'); await refreshActivity();
        } catch (e) {text('crw-progress-note', e.message);} finally {button.disabled = false;}
      });
      box.append(row);
    }
    $('crw-progress-actions').append(box);
  }
  // Trim (thatguygab, 2026-10-30: "Sometimes I just want to trim the video to match the VO but I need to prompt it"): a
  // new start and end, and one part cut out if wanted, cut by FFmpeg on this computer (cr_trim). No AI, no cost.
  const trim = {slug: '', duration: 0, start: 0, end: 0, cutOn: false, cutFrom: 0, cutTo: 0, previewing: false, busy: false};
  const TRIM_FIELDS = {start: 'crw-trim-start', end: 'crw-trim-end', cutFrom: 'crw-trim-cut-from', cutTo: 'crw-trim-cut-to'};
  function clock(t) {t = Math.round(Math.max(0, Number(t) || 0) * 10) / 10; const m = Math.floor(t / 60); return `${m}:${(t - m * 60).toFixed(1).padStart(4, '0')}`;}
  function seconds(value) {             // "1:05.2", "65.2" or "1:02:03" → seconds; NaN when it isn't a time
    const parts = String(value || '').trim().split(':'); let total = 0;
    for (const p of parts) {if (!/^(\d+\.?\d*|\.\d+)$/.test(p)) return NaN; total = total * 60 + Number(p);}
    return total;
  }
  function trimParts() {
    const cut = trim.cutOn && trim.cutTo > trim.cutFrom;
    const parts = cut ? [[trim.start, Math.min(trim.end, Math.max(trim.start, trim.cutFrom))], [Math.max(trim.start, Math.min(trim.end, trim.cutTo)), trim.end]] : [[trim.start, trim.end]];
    return parts.filter(([a, b]) => b - a > 0.05);
  }
  function drawTrim() {
    const d = trim.duration || 1, at = t => Math.max(0, Math.min(100, t / d * 100)), v = $('crw-output-video');
    Object.assign($('crw-trim-kept').style, {left: at(trim.start) + '%', width: at(trim.end) - at(trim.start) + '%'});
    const cut = trim.cutOn && trim.cutTo > trim.cutFrom, a = Math.max(trim.start, trim.cutFrom), b = Math.min(trim.end, trim.cutTo);
    hide('crw-trim-gap', !(cut && b > a)); Object.assign($('crw-trim-gap').style, {left: at(a) + '%', width: Math.max(0, at(b) - at(a)) + '%'});
    $('crw-trim-handle-start').style.left = at(trim.start) + '%'; $('crw-trim-handle-end').style.left = at(trim.end) + '%';
    $('crw-trim-head').style.left = at(v.currentTime || 0) + '%';
    for (const [key, id] of Object.entries(TRIM_FIELDS)) if (document.activeElement !== $(id)) {$(id).value = clock(trim[key]); $(id).removeAttribute('aria-invalid');}
    const kept = trimParts().reduce((sum, [x, y]) => sum + y - x, 0), cutS = trim.duration - kept;
    const change = cutS >= 0.05 && kept >= 1;
    text('crw-trim-summary', kept < 1 ? 'Keep at least a second of video.' : change ? `New length ${clock(kept)}, ${clock(cutS)} cut (was ${clock(trim.duration)}).` : 'Drag the handles or set a start and end to trim.');
    $('crw-trim-apply').disabled = trim.busy || !change; $('crw-trim-preview').disabled = trim.busy || kept < 1;
  }
  function setTrim(key, t) {
    const d = trim.duration; t = Math.max(0, Math.min(d, t));
    if (key === 'start') trim.start = Math.min(t, Math.max(0, trim.end - 1));
    else if (key === 'end') trim.end = Math.max(t, Math.min(d, trim.start + 1));
    else if (key === 'cutFrom') {trim.cutFrom = t; if (trim.cutTo < t) trim.cutTo = Math.min(d, t + 1);}
    else {trim.cutTo = t; if (trim.cutFrom > t) trim.cutFrom = Math.max(0, t - 1);}
    drawTrim();
  }
  function stopPreview() {trim.previewing = false; text('crw-trim-preview', 'Preview');}
  function previewTrim() {
    const v = $('crw-output-video'), parts = trimParts();
    if (trim.previewing) {v.pause(); stopPreview(); return;}
    if (!parts.length) return;
    trim.previewing = true; text('crw-trim-preview', 'Stop preview'); v.currentTime = parts[0][0]; v.play().catch(() => {});
    const step = () => {                          // plays the kept parts only: jumps the cut, stops at the new end
      if (!trim.previewing) return;
      const t = v.currentTime, next = parts.find(([, b]) => t < b - 0.03);
      if (!next || v.ended) {v.pause(); stopPreview(); drawTrim(); return;}
      if (t < next[0] - 0.08) v.currentTime = next[0];
      $('crw-trim-head').style.left = Math.min(100, t / (trim.duration || 1) * 100) + '%';
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  function busyTrim(on) {
    trim.busy = on; $('crw-trim').classList.toggle('crw-trim-busy', on); hide('crw-trim-progress', !on);
    for (const id of [...Object.values(TRIM_FIELDS), 'crw-trim-cut-on', 'crw-trim-cancel', 'crw-trim-undo']) $(id).disabled = on;
    if (on) {$('crw-trim-progress-bar').style.width = '0%';} drawTrim();
  }
  function showTrimState(s) {
    if (s.duration) trim.duration = s.duration;
    hide('crw-trim-undo-row', !s.trimmed);
    if (s.trimmed) text('crw-trim-undo-text', `Trimmed from ${clock(s.original_duration)} to ${clock(s.duration || trim.duration)}. The Narration and Subtitles downloads are from before the trim.`);
  }
  function releaseTrimmed(slug) {      // every player lets go of the file; the viewer's own comes back by reloadOutput
    const v = $('crw-output-video'); v.pause(); v.removeAttribute('src'); v.load(); return releaseVideo(slug);
  }
  function reloadOutput(slug) {        // the new file, past the browser's copy of the old one
    if (!$('crw-output').open || state.currentOutput?.slug !== slug) return;
    $('crw-output-video').src = `/f/video/${encoded(slug)}?v=${Date.now()}`;
  }
  async function watchTrim(slug, putBack) {
    for (;;) {
      await new Promise(done => setTimeout(done, 800));
      let s; try {s = await api(`/cr-workspace/trim/${encoded(slug)}`);} catch (e) {s = {running: false, error: e.message};}
      if (s.running) {if (trim.slug === slug) {$('crw-trim-progress-bar').style.width = Math.round((s.progress || 0) * 100) + '%'; $('crw-trim-progress-bar').parentElement.setAttribute('aria-valuenow', String(Math.round((s.progress || 0) * 100)));} continue;}
      putBack(); reloadOutput(slug);
      if (trim.slug !== slug) {toast(s.error || 'Your video is trimmed.'); return;}
      busyTrim(false); showTrimState(s);
      if (s.error) {text('crw-trim-note', s.error); return;}
      hide('crw-trim', true); $('crw-output-trim').setAttribute('aria-expanded', 'false'); text('crw-trim-note', '');
      text('crw-output-message', `Trimmed to ${clock(s.duration)}. The untrimmed video is kept: Undo trim puts it back.`);
      return;
    }
  }
  async function applyTrim() {
    const slug = trim.slug; if (!slug || trim.busy) return;
    $('crw-output-video').pause(); stopPreview();
    const cut = trim.cutOn && trim.cutTo > trim.cutFrom;
    busyTrim(true); text('crw-trim-note', 'Trimming on this computer. A long video takes a few minutes; you can close this window meanwhile.');
    const putBack = releaseTrimmed(slug);            // Windows can't replace a file a player is still reading
    try {await api(`/cr-workspace/trim/${encoded(slug)}`, {method: 'POST', body: {start: trim.start, end: trim.end, remove: cut ? [trim.cutFrom, trim.cutTo] : null}}); watchTrim(slug, putBack);}
    catch (e) {putBack(); reloadOutput(slug); busyTrim(false); text('crw-trim-note', e.message);}
  }
  async function undoTrim() {
    const slug = trim.slug; if (!slug) return; $('crw-trim-undo').disabled = true;
    const putBack = releaseTrimmed(slug);
    try {const r = await api(`/cr-workspace/trim/${encoded(slug)}/undo`, {method: 'POST', body: {}}); putBack(); reloadOutput(slug);
      showTrimState({trimmed: false, duration: r.duration}); hide('crw-trim', true); $('crw-output-trim').setAttribute('aria-expanded', 'false');
      text('crw-output-message', 'The untrimmed video is back.');}
    catch (e) {putBack(); reloadOutput(slug); text('crw-output-message', e.message);}
    finally {$('crw-trim-undo').disabled = false;}
  }
  async function loadTrim(slug) {
    trim.slug = slug; trim.busy = false; stopPreview(); hide('crw-trim', true); hide('crw-trim-undo-row', true); text('crw-trim-note', '');
    $('crw-output-trim').setAttribute('aria-expanded', 'false'); busyTrim(false);
    try {const s = await api(`/cr-workspace/trim/${encoded(slug)}`); if (trim.slug !== slug) return; showTrimState(s);
      if (s.running) {hide('crw-trim', false); busyTrim(true); text('crw-trim-note', 'Trimming on this computer.'); watchTrim(slug, releaseTrimmed(slug));}
      else if (s.error) text('crw-trim-note', s.error);}
    catch (_) {/* trimming is optional: the viewer works without it */}
  }
  function toggleTrim() {
    const open = $('crw-trim').hidden, v = $('crw-output-video');
    if (open) {
      if (Number.isFinite(v.duration) && v.duration > 0) trim.duration = v.duration;
      if (!trim.duration) {text('crw-output-message', 'The video is still loading. Try Trim again in a moment.'); return;}
      Object.assign(trim, {start: 0, end: trim.duration, cutOn: false, cutFrom: 0, cutTo: 0}); $('crw-trim-cut-on').checked = false; hide('crw-trim-cut-fields', true);
    } else {v.pause(); stopPreview();}
    hide('crw-trim', !open); $('crw-output-trim').setAttribute('aria-expanded', String(open)); drawTrim();
  }
  function wireTrim() {
    const v = $('crw-output-video'), bar = $('crw-trim-bar');
    $('crw-output-trim').addEventListener('click', toggleTrim);
    $('crw-trim-cancel').addEventListener('click', () => {if (!$('crw-trim').hidden) toggleTrim();});
    $('crw-trim-preview').addEventListener('click', previewTrim);
    $('crw-trim-apply').addEventListener('click', applyTrim);
    $('crw-trim-undo').addEventListener('click', undoTrim);
    v.addEventListener('timeupdate', () => {if (!$('crw-trim').hidden && !trim.previewing) $('crw-trim-head').style.left = Math.min(100, v.currentTime / (trim.duration || 1) * 100) + '%';});
    v.addEventListener('pause', () => {if (trim.previewing && !v.seeking) stopPreview();});
    $('crw-trim-cut-on').addEventListener('change', e => {
      trim.cutOn = e.target.checked; hide('crw-trim-cut-fields', !trim.cutOn);
      if (trim.cutOn && !(trim.cutTo > trim.cutFrom)) {const from = Math.max(trim.start, Math.min(trim.end - 1, v.currentTime || (trim.start + trim.end) / 2 - 0.5)); trim.cutFrom = from; trim.cutTo = Math.min(trim.end, from + 1);}
      drawTrim();
    });
    for (const [key, id] of Object.entries(TRIM_FIELDS)) $(id).addEventListener('change', () => {
      const t = seconds($(id).value); if (!Number.isFinite(t)) {$(id).setAttribute('aria-invalid', 'true'); text('crw-trim-summary', 'Type a time like 1:05.2 (minutes:seconds) or 65.2.'); return;}
      setTrim(key, t); v.currentTime = trim[key];
    });
    for (const button of all('[data-trim-set]')) button.addEventListener('click', () => setTrim(button.dataset.trimSet, v.currentTime || 0));
    const at = e => {const r = bar.getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * trim.duration;};
    bar.addEventListener('pointerdown', e => {if (e.target.classList.contains('crw-trim-handle') || trim.busy) return; stopPreview(); v.currentTime = at(e); drawTrim();});
    for (const key of ['start', 'end']) {
      const handle = $(`crw-trim-handle-${key}`);
      handle.addEventListener('pointerdown', e => {if (trim.busy) return; e.preventDefault(); stopPreview(); v.pause(); handle.setPointerCapture(e.pointerId);});
      handle.addEventListener('pointermove', e => {if (!handle.hasPointerCapture(e.pointerId)) return; setTrim(key, at(e)); v.currentTime = trim[key];});
      handle.addEventListener('keydown', e => {
        const step = {ArrowLeft: -1, ArrowRight: 1}[e.key]; if (!step) return; e.preventDefault();
        setTrim(key, trim[key] + step * (e.shiftKey ? 1 : 0.1)); v.currentTime = trim[key];
      });
    }
  }
  async function openOutput(job) {
    try {
      const data = await api(`/api/result/${encoded(job.slug)}`); if (!data.video) throw new Error('This project has no finished video to open yet.');
      for(const player of all('.crw-video-preview'))player.pause();state.currentOutput = job; text('crw-output-title',job.title || 'Your video'); text('crw-output-message','');
      $('crw-output-video').poster=`/cr-workspace/preview/project/${encoded(job.slug)}.jpg`;$('crw-output-video').src = `/f/video/${encoded(job.slug)}`; $('crw-output-download').href = `/f/video/${encoded(job.slug)}`;
      $('crw-output-editor').href = `/editor/${encoded(job.slug)}`; $('crw-output-editor').hidden = job.editable === false;
      text('crw-output-editor-label', 'Open timeline'); hide('crw-output-timing', job.editable === false);
      // A Ranking Short: its own editor (change a line, swap a clip, remake), the owner's "mini timeline for this format"
      try {const rk = await api(`/cr-ranking/edit/${encoded(job.slug)}`); if (rk && rk.slots) {$('crw-output-editor').href = `/cr-ranking-edit?job=${encoded(job.slug)}`; text('crw-output-editor-label', 'Edit countdown'); $('crw-output-editor').hidden = false; hide('crw-output-timing', true);}} catch (_) {}
      const exports = [['audio','Narration','audio'],['script','Script','script'],['srt','Subtitles','srt'],['desc','Description','desc']];
      $('crw-output-exports').replaceChildren(); for (const [key,label,kind] of exports) if (data[key]) {const a=el('a','crw-export-link',label);a.href=`/f/${kind}/${encoded(job.slug)}`;a.download='';$('crw-output-exports').append(a);}
      const thumbs = (data.thumbs || data.thumbnails || []).map(name => typeof name === 'string' ? name : name?.name).filter(Boolean);
      for (const [i, filename] of thumbs.entries()) {const a=el('a','crw-export-link',thumbs.length > 1 ? `Thumbnail ${i + 1}` : 'Thumbnail');a.href=`/f/thumb/${encoded(job.slug)}/${encoded(filename)}`;a.download='';$('crw-output-exports').append(a);}
      try {const saved = await api(`/cr-workspace/project/${encoded(job.slug)}`); const lines = (saved.sound_check || []).map(r => (r.state === 'ok' ? '✓ ' : '• ') + r.text);
        // a video drawn by its style's own code: no timeline (its minutes are whole animations), and why, plainly
        if (saved.no_timeline) {$('crw-output-editor').hidden = true; hide('crw-output-timing', true); if (saved.improve) {$('crw-output-editor').href = saved.improve; text('crw-output-editor-label', 'Improve this style'); $('crw-output-editor').hidden = false;}}
        text('crw-output-message', [saved.no_timeline || '', lines.length ? 'Sound check: ' + lines.join(' · ') : ''].filter(Boolean).join(' '));} catch (_) {/* the sound check is optional */}
      $('crw-output').showModal(); loadTrim(job.slug);
    } catch (e) {toast(e.message);}
  }
  function celebrate(job) {
    const box = $('crw-finished'); if (!box) return;
    box.replaceChildren();
    const copy = el('div','');copy.append(el('strong','',`“${job.title || 'Your video'}” is ready`),el('span','','Watch it, then share it in the Discord. We feature the best community videos.'));
    const watch = el('button','crw-primary-button','Watch video');watch.type='button';watch.addEventListener('click',()=>{box.hidden=true;openOutput({slug:job.slug,title:job.title,editable:true});});
    const share = el('a','crw-secondary-button','Share in Discord ↗');share.href=DISCORD_URL;share.target='_blank';share.rel='noopener';share.dataset.discord='finished-banner';
    const close = el('button','crw-icon-button','×');close.type='button';close.setAttribute('aria-label','Dismiss');close.addEventListener('click',()=>{box.hidden=true;});
    box.append(copy,watch,share,close);box.hidden=false;
    if (document.hidden) {
      state.readyTitle = job.title || 'Your video';
      try {if ('Notification' in window && Notification.permission === 'granted') {const n = new Notification('Your video is ready', {body: state.readyTitle, icon: '/cr-workspace/icon.svg?state=done', tag: 'cr-ready-' + (job.slug || '')}); n.onclick = () => {window.focus(); n.close();};}} catch (_) {/* notifications are optional */}
    }
    tabStatus();
  }
  // The browser tab says what the studio is doing, so a long video can run in the background: a violet dot and
  // "Making …" while it works, a green dot and "Ready: …" when a video finished while you were in another tab.
  const BASE_TITLE = document.title;
  function tabStatus() {
    const running = state.queue.filter(q=>q.state==='running'), queued = state.queue.filter(q=>q.state==='queued').length;
    const study = state.studies.find(x=>x.state==='running');
    let title = BASE_TITLE, dot = '';
    if (state.readyTitle) {title = `Ready: ${state.readyTitle.slice(0,50)} · ChannelRecipe`; dot = 'done';}
    else if (running.length) {title = `Making “${(running[0].title || 'your video').slice(0,40)}”${queued?` (+${queued} queued)`:''} · ChannelRecipe`; dot = 'busy';}
    else if (study) {title = `Learning a style${Number.isFinite(study.percent)?' '+Math.round(study.percent)+'%':''} · ChannelRecipe`; dot = 'busy';}
    if (document.title !== title) document.title = title;
    const icon = $('crw-favicon'), href = '/cr-workspace/icon.svg' + (dot ? '?state=' + dot : '');
    if (icon && icon.getAttribute('href') !== href) icon.setAttribute('href', href);
  }
  document.addEventListener('visibilitychange', () => {if (!document.hidden && state.readyTitle) {state.readyTitle = ''; tabStatus();}});
  // back from a top-up tab: the balance (and so the cloud choice) is read again
  window.addEventListener('focus', () => {if (state.renderOn === 'cloud') {state.cloudQuoteKey = ''; refreshCloud();}});
  // Shorts on hold (cr_queue): a long batch stops on what every Short would hit (clip watches used up, YouTube or
  // Claude limits), or a Studio closed before they started. Nothing of theirs was spent; the creator decides.
  function drawHeld(q) {
    const held = q?.held || [];
    state.heldScope = held.length ? q.scope || '' : ''; state.heldReason = held.length ? q.reason || '' : '';
    for (const box of all('[data-held-notice]')) {
      box.replaceChildren(); box.hidden = !held.length; if (!held.length) continue;
      const n = held.length, names = held.slice(0, 3).map(h => `“${h.title}”`).join(', ') + (n > 3 ? ` and ${n - 3} more` : '');
      box.append(el('strong', '', `${n} ${n === 1 ? 'video is' : 'videos are'} on hold`),
        el('span', '', `${q.reason ? q.reason + ' ' : ''}Nothing was spent on ${n === 1 ? 'it' : 'them'} yet: ${names}.`));
      const actions = el('div', 'crw-held-actions');
      const go = el('button', 'crw-primary-button', n === 1 ? 'Carry on' : `Carry on with all ${n}`); go.type = 'button';
      // Out of clip watches: carrying on now only helps with credits (0.02 a watch); otherwise it waits for next month.
      const paid = q.code === 'out_of_watches' || q.credits ? el('button', 'crw-secondary-button', 'Carry on using credits') : null;
      if (paid) paid.type = 'button';
      const drop = el('button', 'crw-secondary-button', 'Remove'); drop.type = 'button';
      const buttons = [go, paid, drop].filter(Boolean), busy = on => buttons.forEach(b => b.disabled = on);
      const resume = async credits => {busy(true); state.heldBusy = true;
        try {const r = await api('/cr-queue/resume', {method: 'POST', body: {use_credits: credits}}); drawHeld(r);
          const still = (r.held || []).length;
          toast(r.resumed ? `${r.resumed} queued again${credits ? ', using credits if watches run out' : ''}, made one at a time.${still ? ` ${still} still on hold: ${r.reason}` : ''}`
            : r.checking ? 'Studio is already checking them. They go back in the queue in a moment.'
            : still ? `Still on hold: ${r.reason || 'their setup needs attention.'}` : 'Nothing was on hold.'); await refreshActivity();}
        catch (e) {toast(e.message); busy(false);} finally {state.heldBusy = false;}};
      go.addEventListener('click', () => resume(false));
      if (paid) paid.addEventListener('click', () => resume(true));
      drop.addEventListener('click', async () => {if (!confirm(`Remove ${n === 1 ? 'this video' : `these ${n} videos`} from the queue?`)) return; busy(true); state.heldBusy = true;
        try {const r = await api('/cr-queue/drop', {method: 'POST'}); drawHeld(r); toast(r.removed ? 'Removed from the queue.' : 'Nothing was on hold.');}
        catch (e) {toast(e.message); busy(false);} finally {state.heldBusy = false;}});
      actions.append(...buttons); box.append(actions);
      if (q.auto?.usage_hold) {   // 136: a usage-limit hold carries on by itself after Claude's reset
        const row = el('p', 'crw-field-help crw-carry-on-note'), sw = el('button', 'crw-text-button'); sw.type = 'button';
        row.append(document.createTextNode(q.auto.on ? `Carries on by itself at ${q.auto.at || 'the reset'}. Keep Studio open. ` : 'Waits for you to press Carry on. '));
        sw.textContent = q.auto.on ? 'Turn off' : 'Carry on by itself';
        sw.addEventListener('click', async () => {sw.disabled = true;
          try {const r = await api('/cr-queue/auto', {method: 'POST', body: {on: !q.auto.on}}); drawHeld(r);} catch (e) {toast(e.message); sw.disabled = false;}});
        row.append(sw); box.append(row);
      }
    }
  }
  async function refreshActivity(initial = false) {
    if (state.refresh) return state.refresh;
    state.refresh = (async()=>{
      const results = await Promise.allSettled([api('/api/queue'),api('/cr-workspace/activity'), initial || state.page === 'projects' ? api('/api/jobs') : Promise.resolve(null), api('/cr-queue'),
        initial || state.page === 'projects' ? api('/cr-workspace/stopped') : Promise.resolve(null)]);
      if (results[4].status==='fulfilled' && results[4].value) state.stopped=results[4].value.projects || [];
      if (results[3].status==='fulfilled' && !state.heldBusy) drawHeld(results[3].value);
      if (results[0].status==='fulfilled') {
        const watched = state.queue.filter(q=>['running','queued'].includes(q.state));
        state.queue = results[0].value.jobs || [];
        // A project this page watched in production just finished (it either
        // reports done or leaves the queue): confirm with its status, then say so.
        for (const was of watched) {
          const now = state.queue.find(q=>q.slug===was.slug);
          if (now && ['running','queued'].includes(now.state)) continue;
          api(`/api/status/${encoded(was.slug)}`).then(st=>{if(st.done && st.state==='done')celebrate({...was,...(now||{})});}).catch(()=>{});
        }
      }
      if (results[1].status==='fulfilled') {state.activityLoaded=true;state.busy=results[1].value.busy===true || results[0].status==='fulfilled' && results[0].value.busy===true;state.studies=results[1].value.operations || [];state.otherStudies=Number(results[1].value.other_account || 0);}
      if (results[2].status==='fulfilled' && results[2].value) state.jobs=results[2].value.jobs || [];
      const active = state.studies.find(x=>x.state==='running') || state.queue.find(x=>['running','queued'].includes(x.state));
      const notice=$('crw-active-notice');notice.replaceChildren();notice.hidden=!state.busy;
      const waiting = state.queue.filter(q=>q.state==='queued').length;
      if (state.busy) {notice.append(el('strong','',active?.label || active?.title || 'Production in progress'),el('span','',active?.operation_id?'Your reference study is using the creative workspace.':waiting?`${waiting} more ${waiting===1?'video is':'videos are'} waiting in the queue. Studio makes them one at a time.`:'This studio is finishing a project. Videos you create now join the queue.'));
        const a=el('a','crw-inline-link','View progress');a.href=active?.link || '#projects';notice.append(a);
        if ('Notification' in window && Notification.permission === 'default') {
          const ask=el('button','crw-inline-link','Notify me when it’s ready');ask.type='button';
          ask.addEventListener('click',async()=>{try{await Notification.requestPermission();}catch(_){}ask.remove();toast(Notification.permission==='granted'?'We’ll let you know when it’s ready, even in another tab.':'Notifications are off. The tab still shows when it’s ready.');});
          notice.append(ask);
        }}
      renderProjects(); if(state.page==='styles')renderStyles(); gate(); tabStatus(); await refreshProgress();
    })().finally(()=>{state.refresh=null;}); return state.refresh;
  }
  function schedule() {clearTimeout(state.timer);state.timer=setTimeout(async()=>{await refreshActivity();schedule();},document.hidden?15000:state.busy||state.openJob?2500:10000);}
  function payload() {
    const title = [$('crw-title').value.trim(),...$('crw-batch-titles').value.split('\n').map(v=>v.trim()).filter(Boolean)].filter(Boolean).join('\n');
    if (!title) throw new Error('Give your video a title or idea.'); if (title.split('\n').some(t=>t.length>280)) throw new Error('Keep each title under 280 characters. Put detailed guidance in Extra instructions.'); if (title.split('\n').length>30) throw new Error('Create up to 30 titles in one batch.'); if (!state.selected) throw new Error('Choose a visual recipe.'); const short=isShort(state.selected); if (short) {const sec=Number($('crw-seconds').value); const most=shortMax(state.selected); if (state.narration!=='own' && !scriptSetsLength() && (!Number.isInteger(sec)||sec<15||sec>most)) throw new Error(`Choose a Short length between 15 and ${most} seconds${most>=120?` (${most/60} minutes)`:''}.`); if (state.narration==='own' && !takesRecording(state.selected)) throw new Error(`${state.selected.label || 'This Shorts recipe'} writes and voices its own narration. Choose AI narration.`);} else {const duration=Number($('crw-minutes').value); if (!Number.isInteger(duration)||duration<1||duration>60) throw new Error('Choose a whole-number duration between 1 and 60 minutes.');}
    if (state.input==='script' && !$('crw-script').value.trim()) throw new Error('Paste your narration script, or choose My idea.');
    if (state.narration==='own' && !state.audio) throw new Error('Choose your narration recording first.');
    if (state.narration==='own' && title.includes('\n')) throw new Error('Use one title for an uploaded narration recording.');
    const features=featureValues(); const steps=['script','voiceover','images','pexels','video'];if(checked('crw-thumbnails'))steps.push('thumbnail');
    const p={title,style:state.selected.name,minutes:number('crw-minutes',10,1,60),steps,
      script:state.input==='script'?$('crw-script').value.trim():'',extra:withPalette($('crw-extra').value.trim(),features),byo_audio:state.narration==='own'?state.audio:'',
      burn_subs:checked('crw-captions'),cr_captions:checked('crw-captions')&&state.selected?.captions===false?'on':'',force:false,thumb_count:number('crw-thumbnail-count',2,1,4),
      desc:checked('crw-description'),chapters:checked('crw-description')?number('crw-chapters',5,0,20):0,
      sources:checked('crw-description')&&checked('crw-sources')?number('crw-source-count',3,0,10):0,
      features,render_backend:features.threed&&checked('crw-fast-toggle')&&!strict()?'manimgx':'original',
      character:strict()||pictureUse()==='none'?'':$('crw-character').value.trim(),character_image:strict()||pictureUse()==='none'?'':$('crw-character-image').value,
      avatar_id:features.avatar&&!strict()?$('crw-avatar-id').value:'',avatar_s:number('crw-avatar-seconds',8,0,15),avatar_count:number('crw-avatar-count',1,1,6),
      offer:$('crw-offer').value,offer_plugs:number('crw-offer-plugs',0,0,2),panels:state.selected.panels?state.panels:'',cta:ctaValue(),
      pictures_per_min:state.selected.pictures&&Number($('crw-pictures').value)!==state.selected.pictures.default?Number($('crw-pictures').value):null,
      threed_look:threedLook(features), threed_quick:!!(features.threed && !strict() && checked('crw-threed-quick')),
      carry_on_after_reset:checked('crw-carry-on'), frame_check:state.selected?.frame_check?checked('crw-frame-check'):undefined,
      language:$('crw-language').value||'en'};
    if(short&&isRanking(state.selected)){const handle=$('crw-rank-handle').value.trim().replace(/[^@\w.]/g,'').slice(0,40);
      // A Short to remake: any YouTube link form (Shorts, watch, youtu.be, m., any case), sent as one plain link, for one topic
      const pasted=$('crw-rank-reference').value.trim(), refId=(/(?:youtu\.be\/|youtube\.com\/(?:shorts\/|watch\?(?:[^#]*&)?v=|live\/|embed\/))([A-Za-z0-9_-]{11})/i.exec(pasted)||[])[1]||'';
      if(pasted&&!refId)throw new Error('Paste a YouTube Short’s link to remake, or leave it empty.');
      if(refId&&title.includes('\n'))throw new Error('A Short to remake goes with one topic. Clear its link, or make that topic on its own.');
      const reference=refId?'https://www.youtube.com/watch?v='+refId:'';
      const ranking={ranks:number('crw-ranks',5,3,10),commentary:checked('crw-rank-commentary'),booms:checked('crw-rank-booms'),sfx:$('crw-rank-sfx').value,
        punch_ins:checked('crw-rank-punch'),clean:checked('crw-rank-clean'),captions:checked('crw-rank-captions'),use_credits:checked('crw-rank-credits'),...(handle?{handle}:{}),...(reference?{reference}:{})};
      p.extra=`[[ranking=${JSON.stringify(ranking)}]] `+(p.extra||'');}
    if(short){p.minutes=1;p.extra=`[[short_seconds=${number('crw-seconds',25,15,shortMax(state.selected))}]] `+(p.extra||'');p.avatar_id='';p.cta=null;p.offer='';if(pictureUse()!=='avatar'){p.character='';p.character_image='';}p.threed_look='';p.threed_quick=false;}
    if(p.panels && title.includes('\n')) throw new Error('Use one title for a set of panels.');
    if(state.selected.auto_style)p.auto_style=checked('crw-adaptive'); return p;
  }
  // A batch of Ranking Shorts: at most 15, each topic once, and an honest word on clip watches before it starts.
  async function rankingBatchOk(p) {
    if (!isRanking(state.selected)) return true;
    const seen = new Set(), titles = p.title.split('\n').filter(t => {const k = t.toLowerCase().split(/\s+/).join(' '); if (seen.has(k)) return false; seen.add(k); return true;});
    if (titles.length > 15) {error('Queue up to 15 Ranking Shorts at once. They are made one at a time.'); return false;}
    p.title = titles.join('\n');
    if (titles.length < 2) return true;
    let a; try {a = await api('/cr-ranking/allowance');} catch (_) {return true;}   // the run itself checks again
    if (a.limit == null) return true;
    const lo = (a.per_short?.low || 30) * titles.length, hi = (a.per_short?.high || 60) * titles.length;
    const credits = /"use_credits":true/.test(p.extra || '');
    if (a.remaining >= hi || credits) return true;
    const fit = Math.floor(a.remaining / (a.per_short?.high || 60));
    return confirm(`${titles.length} Ranking Shorts use about ${lo} to ${hi} clip watches, and you have ${a.remaining} left this month (about ${fit} Short${fit === 1 ? '' : 's'}). When they run out, the Shorts still waiting go on hold with nothing spent, and you can carry on next month or carry on using credits. Queue all ${titles.length}?`);
  }
  // Studio Cloud: the engine's own recipes can render on a ChannelRecipe machine instead of this computer, paid from
  // the account's cloud balance (ChannelRecipe's add-on recipes, 3D, FOLIO and your own recording stay here for now).
  function cloudBlock() {
    const r=state.selected||{}, f=featureValues();
    if(/^cr-shorts/.test(r.name||''))return 'Shorts render on this computer for now.';
    if(r.name==='cr-manga-recaps'||r.panels)return 'Recaps made from your own panels render on this computer.';
    if(r.name==='folio')return 'FOLIO renders on this computer: every shot is drawn by your Claude Code.';
    if(state.narration==='own')return 'Your own recording renders on this computer.';
    if($('crw-character-image').value&&!strict())return 'A character picture of your own renders on this computer for now.';
    if(($('crw-language').value||'en')!==(r.language||'en'))return `A video in ${languageName($('crw-language').value)} renders on this computer for now.`;
    return '';
  }
  function cloudChoice() {
    const info=state.cloudInfo, box=$('crw-cloud-choice'); if(!box)return;
    // Studio Cloud runs on the creator's own Modal account (owner, 2026-10-29): without one, the choice says where to add it
    const offer=!info?.available && info?.byo && !!info?.setup_url;
    box.hidden=!info?.available && !offer; if(!info?.available){state.renderOn='local';}
    if(offer){box.querySelector('[data-render-on="cloud"]').disabled=true;chooseGroup('[data-render-on]','renderOn','local');hide('crw-cloud-topup',true);
      const note=$('crw-cloud-note');note.replaceChildren(document.createTextNode('Want it off this computer? Studio Cloud renders on your own Modal account (Modal bills you by the second; several videos render at once). '));
      const a=el('a','',`Add your Modal account in Setup`);a.href=info.setup_url;note.append(a);return;}
    if(!info?.available)return;
    if(!state.selected)return;
    const gpu=!!featureValues().threed, m=(gpu?info.machines?.gpu:info.machines?.cpu)||{};
    const why=cloudBlock(), rate=(m.price_per_hr||(gpu?2.4:1.2)).toFixed(2), balance=(info.balance_usd||0).toFixed(2);
    box.querySelector('[data-render-on="cloud"]').disabled=!!why; if(why)state.renderOn='local';
    chooseGroup('[data-render-on]','renderOn',state.renderOn||'local');
    // When the cloud is the better choice, say so: this computer is already making a video, or a long one would tie it up.
    const minutes=number('crw-minutes',10,1,60), suggest=!why&&state.renderOn!=='cloud'
      ? (state.busy?'Your computer is making another video, so on this computer this one waits its turn in the queue. Studio Cloud can make it at the same time. '
        :minutes>=15?`A ${minutes}-minute video keeps this computer busy for a long time. Studio Cloud renders it while you keep working. `:'')
      : '';
    box.classList.toggle('is-suggested', !!suggest);
    if (!state.submitting) createLabel();
    if (info.byo) {
      text('crw-cloud-note', why || (state.renderOn==='cloud'
        ? `The script, voice and pictures are made here with your Claude Code, and YouTube clips come down on your own connection; then your own Modal machine${gpu?' with a graphics card renders the 3D scenes and':''} does the heavy rendering, at about $${rate} an hour of Modal time billed to your Modal account. It renders off this computer and several videos render at once; one short video isn't faster. Keep Studio open while it renders.`
        : `${suggest}Or render on your own Modal account at about $${rate} an hour and keep your computer free.`));
      if (state.renderOn==='cloud' && !why) cloudQuote(); else hide('crw-cloud-topup', true);
      return;
    }
    text('crw-cloud-note', why || (state.renderOn==='cloud'
      ? `The script, voice and pictures are made here with your Claude Code, and YouTube clips come down on your own connection; a ChannelRecipe machine${gpu?' with a graphics card renders the 3D scenes and':''} does the heavy rendering at $${rate} an hour${gpu?'':' (a 10-minute video is usually under $1)'}. It reserves its most before it starts; you pay only what it used. Balance: $${balance}. Keep Studio open while it renders.`
      : `${suggest}Or render on a ChannelRecipe machine at about $${rate} an hour and keep your computer free. Balance: $${balance}.`));
    if (state.renderOn==='cloud' && !why) cloudQuote(); else hide('crw-cloud-topup', true);
  }
  // Top up first (owner, 2026-10-28): with Studio Cloud chosen, Create shows what these videos reserve against the
  // balance before anything starts, and a balance that doesn't cover it offers the top-up chunks instead of starting.
  function cloudQuote() {
    const titles=[$('crw-title').value.trim(),...$('crw-batch-titles').value.split('\n').map(v=>v.trim())].filter(Boolean);
    const body={style:state.selected?.name||'',minutes:number('crw-minutes',10,1,60),features:featureValues(),titles:Math.max(1,titles.length)}, key=JSON.stringify(body);
    if (state.cloudQuoteKey===key && state.cloudQuote) {cloudQuoteShow(); return;}
    clearTimeout(cloudQuote.timer);
    cloudQuote.timer=setTimeout(async()=>{
      state.cloudQuoteKey=key;
      let q; try {q=await api('/cr-cloud/quote',{method:'POST',body});} catch(e) {q={available:false,why:e.message};}
      if (state.cloudQuoteKey!==key) return;
      state.cloudQuote=q; cloudQuoteShow(); gate();
    },400);
  }
  function cloudShort() {const q=state.cloudQuote; return state.renderOn==='cloud' && state.cloudInfo?.available && !cloudBlock() && !!q && q.available!==false && q.short_by_usd>0;}
  function cloudQuoteShow() {
    const q=state.cloudQuote; if (!q || state.renderOn!=='cloud' || cloudBlock()) {hide('crw-cloud-topup', true); return;}
    const usd=v=>`$${Number(v||0).toFixed(2)}`, these=q.titles>1?`These ${q.titles} videos`:'This video';
    if (q.byo) {
      hide('crw-cloud-topup', true);
      text('crw-cloud-note', q.available===false ? (q.why||'Studio Cloud can\'t price this right now.')
        : `${these}: usually about ${usd(q.expected_usd)} of Modal machine time (about ${q.expected_minutes} min${q.titles>1?' each':''}), at ${usd(q.price_per_hr)} an hour on your Modal account${q.machine==='gpu'?' with a graphics card for the 3D scenes (Modal needs a card on your account for those)':''}. Each machine stops by itself after ${q.max_minutes} min at the most (up to ${usd(q.most_reserved_usd)}). The script, voice and pictures are made here with your Claude Code first; keep Studio open while it renders.${q.deployed?'':' Your first cloud video also sets up Studio\'s machines on your Modal account (about 5 to 10 minutes, once).'}`);
      return;
    }
    text('crw-cloud-note', q.available===false ? (q.why||'Studio Cloud can\'t price this right now.')
      : `${these}: usually about ${usd(q.expected_usd)} of machine time, at ${usd((q.cents_per_min||0)*0.6)} an hour on a ChannelRecipe machine${q.machine==='gpu'?' with a graphics card for the 3D scenes':''}. ${q.titles>1?'They reserve':'It reserves'} up to ${usd(q.most_reserved_usd)} before ${q.titles>1?'their machines start':'its machine starts'}, and you pay only what it used. Balance: ${usd(q.balance_usd)}. The script, voice and pictures are made here with your Claude Code first; keep Studio open while it renders.`);
    const short=cloudShort(); hide('crw-cloud-topup', !short); if (!short) return;
    text('crw-cloud-topup-note', `Top up first: your balance is ${usd(q.balance_usd)}, ${usd(q.short_by_usd)} short of what ${these.toLowerCase()} ${q.titles>1?'reserve':'reserves'}. Nothing is made until it covers it. You pay on channelrecipe.com (Stripe), and the balance is spent only on cloud renders.`);
    const box=$('crw-cloud-chunks'); box.replaceChildren();
    for (const amount of q.chunks_usd||[]) {
      const b=el('button',amount===q.topup_usd?'crw-primary-button':'crw-secondary-button',`Top up $${amount}`); b.type='button';
      b.addEventListener('click',()=>cloudTopUp(amount,b)); box.append(b);
    }
  }
  async function cloudTopUp(amount, button) {
    const tab=window.open('about:blank','_blank');           // opened on the click itself, so no popup blocker stops it
    button.disabled=true;
    try {
      const d=await api('/cr-cloud/topup',{method:'POST',body:{usd:amount}});
      if (tab) {tab.opener=null; tab.location.href=d.url;} else window.open(d.url,'_blank','noopener');
      toast('Finish paying in the new tab. Your balance updates here as soon as it lands.');
      state.cloudQuoteKey='';
    } catch(e) {if (tab) tab.close(); toast(e.message);} finally {button.disabled=false;}
  }
  async function refreshCloud() {
    try {state.cloudInfo=await api('/cr-cloud');} catch(_) {state.cloudInfo=null;}
    cloudChoice(); if(state.page==='projects')cloudPanel();
  }
  async function cloudPanel() {
    if(!state.cloudInfo?.available){hide('crw-cloud-panel',true);return;}
    let d; try {d=await api('/cr-cloud/progress');} catch(_) {return;}
    const working=['preparing','starting','rendering'].includes(d.state)||d.farm==='running';
    hide('crw-cloud-panel', !(working||d.state==='failed'||(d.videos||[]).length));
    text('crw-cloud-balance', d.balance_usd==null?(state.cloudInfo?.byo?'On your Modal account':''):`Balance $${Number(d.balance_usd).toFixed(2)}`);
    text('crw-cloud-status', d.error?`${d.title?d.title+': ':''}${d.error}`:d.message?`${d.title?d.title+': ':''}${d.message}`:(d.videos||[]).length?'Finished cloud renders stay here until you delete them.':'');
    text('crw-cloud-log', (d.lines||[]).join('\n'));
    const list=$('crw-cloud-videos'); list.replaceChildren();
    for(const v of d.videos||[]){
      const row=el('div','crw-cloud-video'); row.append(el('strong','',v.title||v.slug));
      if(v.video){const a=el('a','crw-primary-button','Download');a.href=`/api/farm/file/${encoded(v.slug)}/${encoded(v.video)}`;a.target='_blank';a.rel='noopener';row.append(a);}
      const keep=el('button','crw-secondary-button','Save to Projects');keep.type='button';
      keep.addEventListener('click',async()=>{keep.disabled=true;try{await api(`/api/farm/fetch/${encoded(v.slug)}`,{method:'POST'});toast('Saved on this computer with your other projects.');await refreshActivity(true);}catch(e){toast(e.message);}finally{keep.disabled=false;}});
      const drop=el('button','crw-text-button','Delete from the cloud');drop.type='button';
      drop.addEventListener('click',async()=>{if(!confirm('Delete this video from Studio Cloud? A copy saved to Projects stays.'))return;drop.disabled=true;try{await api(`/api/farm/forget/${encoded(v.slug)}`,{method:'POST'});cloudPanel();}catch(e){toast(e.message);drop.disabled=false;}});
      row.append(keep,drop); list.append(row);
    }
    clearTimeout(cloudPanel.timer); if(working&&state.page==='projects')cloudPanel.timer=setTimeout(cloudPanel,10000);
  }
  async function submit(event) {
    event.preventDefault(); if(state.submitting)return;error(''); let p;
    try {p=payload();} catch(e){error(e.message);return;}
    if(state.renderOn==='cloud'&&state.cloudInfo?.available&&!cloudBlock()){
      state.submitting=true;gate();$('crw-create').textContent='Starting in the cloud…';
      try {await api('/cr-cloud/start',{method:'POST',body:p});save();showPage('projects');toast(state.cloudInfo?.byo?'Studio is preparing your video here. Your Modal machine renders it next.':'Studio is preparing your video here. A ChannelRecipe machine renders it next.');await cloudPanel();}
      catch(e){error(e.message);if(e.details?.quote){state.cloudQuote=e.details.quote;cloudQuoteShow();}} finally{state.submitting=false;gate();}
      return;
    }
    state.submitting=true;gate();$('crw-create').textContent='Checking your video…';
    let ok=false;
    try {ok=await rankingBatchOk(p);} catch(_) {ok=true;}       // the run itself checks again
    if (!ok) {state.submitting=false;gate();return;}
    try {
      // /api/run performs the authoritative option, account and renderer checks
      // before creating work; a second preflight would repeat those requests.
      const result=await api('/api/run',{method:'POST',body:p});$('crw-rank-reference').value='';$('crw-carry-on').checked=true;save();showPage('projects');   // a Short to remake and carrying on by itself go with that video only
      const first=(result.queued||[])[0], n=(result.queued||[]).length, many=n>1?`These ${n} videos`:'It';
      const said=first?.held?`Added to the queue, on hold with the others: ${first.held}`
        :first&&first.ahead>0?`Added to the queue. ${many} ${n>1?'start':'starts'} by ${n>1?'themselves':'itself'} when the ${first.ahead===1?'video':`${first.ahead} videos`} before ${n>1?'them':'it'} ${first.ahead===1?'finishes':'finish'}. You don't need to stay.`
        :n>1?`Your ${n} videos are queued. Studio makes them one at a time.`:'Your new video project has started.';
      toast([said, ...(result.warnings || [])].join(' '));await refreshActivity(true);
      if(first)await openProgress(typeof first==='string'?{slug:first,title:p.title.split('\n')[0]}:first);
    } catch(e){
      // a title that already stopped with its work saved (cr_recover): carry that one on first
      if(e.details?.resume_first){try{await resumeFirst(e,p);}catch(err){error(err.details?.blockers?.length?err.details.blockers:err.message);showPage('create');}}
      else{error(e.details?.blockers?.length?e.details.blockers:e.message);showPage('create');}
    }finally{state.submitting=false;gate();}
  }
  async function optionalAccounts() {
    if(state.optionalLoaded)return;state.optionalLoaded=true;
    try{const result=await api('/api/characters');state.characters=[...(state.characters||[]),...(result.characters||[]).filter(r=>!(state.characters||[]).some(x=>x.rel===r.rel))];for(const row of result.characters||[]){if([...$('crw-character-image').options].some(x=>x.value===row.rel))continue;const o=el('option','',row.label||row.file);o.value=row.rel;$('crw-character-image').append(o);}characterView();}catch(_){/* Empty reference libraries are optional. */}
    try{const result=await api('/api/products');for(const row of result.products||[]){const o=el('option','',row.title||row.name||row.slug);o.value=row.slug;$('crw-offer').append(o);} hide('crw-offer-section', !(result.products||[]).length);}catch(_){hide('crw-offer-section',true);}
    try{const result=await api(`/api/avatars?style=${encoded(state.selected?.name||'')}`);for(const row of result.avatars||[]){const o=el('option','',row.persona||row.id);o.value=row.id;$('crw-avatar-id').append(o);} if(result.seconds){$('crw-avatar-seconds').min=result.seconds.min;$('crw-avatar-seconds').max=result.seconds.max;}if(result.count)$('crw-avatar-count').max=result.count.max;}catch(_){text('crw-avatar-portraits','Presenter choices are available after account setup.');}
  }
  // Claude, one click from Create (Studio 110). Still on the old API route: Switch to Claude Code (recommended). Only the
  // models' check in the way (it lasts a day; a new Claude Code or Studio asks again): Verify my Claude models. The
  // rest of Claude's setup (install, sign-in): Finish setting up Claude, in setup.
  function apiRoute() {const s = state.setup || {}; return !!s.connected && !!s.brain_mode && s.brain_mode !== 'claudecode';}
  function failingChecks() {return (state.setup?.readiness?.checks || []).filter(c => c && c.ready === false);}
  function modelsOnlyBlocker() {
    const r = state.setup?.readiness || {}, failing = failingChecks();
    if (r.ready === true) return false;
    if (failing.length) return failing.every(c => c.key === 'models');
    const b = r.blockers || []; return b.length > 0 && b.every(x => /Verify (both|my) Claude models/.test(x));
  }
  function readinessAction() {
    if (!state.setup || !state.catalog || mustUpdate()) return null;
    if (apiRoute()) return {kind: 'switch', label: 'Switch to Claude Code (recommended)'};
    if (modelsOnlyBlocker()) return {kind: 'verify', label: 'Verify my Claude models'};
    const failing = failingChecks();
    if (failing.length && failing.every(c => ['claude', 'mcp', 'models'].includes(c.key))) return {kind: 'setup', label: 'Finish setting up Claude'};
    return null;
  }
  async function claudeStep(kind, auto = false) {
    if (state.claudeBusy) return;
    if (kind === 'setup') {location.href = '/cr-setup'; return;}
    state.claudeBusy = kind === 'switch' ? 'Switching to Claude Code and checking your Claude models (about a minute)…' : 'Checking your Claude models (a tiny check, about 20 seconds)…';
    error(''); gate();
    try {
      const result = await api('/cr-claude/setup', {method: 'POST', body: {action: kind, ...(auto ? {auto: true} : {})}});
      if (kind === 'switch' && !result.verified) error(result.message || 'Switched to Claude Code. Finish setting up Claude in setup.');
      else toast(result.message || 'Your Claude models passed their check.');
    } catch (e) {error(e.message);}
    finally {
      try {state.setup = await api('/cr-status');} catch (_) {/* the last check stands */}
      state.claudeBusy = ''; gate();
    }
  }
  $('crw-readiness-action')?.addEventListener('click', () => {const action = readinessAction(); if (action) claudeStep(action.kind);});
  // When the models' check is the only thing in the way, it runs here by itself once (two tiny "reply OK" calls on the
  // creator's Claude) instead of sending them back to setup every morning; if it stops, it says why and the button stays.
  async function autoVerify() {
    const cc = state.setup?.claude_code || {};
    // never while a video is made (the check shares its slot), nor before Studio has said whether one is: the next
    // page load tries
    if (state.autoVerified || !state.activityLoaded || state.busy || apiRoute() || !modelsOnlyBlocker() || !cc.authenticated || !cc.mcp_connected) return;
    state.autoVerified = true;
    // auto: a check that stopped before waits for the button (Studio says so), never runs again by itself
    await claudeStep('verify', true);
  }
  // Saved ideas (the niche agent, /niche-agent in Claude Code): each with its proof; Use fills Create in, never starts
  function ideaLine(i) {const p = i.proof || {}, bits = [];
    if (i.niche) bits.push(i.niche);
    if (p.channel) bits.push(p.channel + (p.subs ? ` · ${compactNumber(p.subs)} subs` : ''));
    if (p.views) bits.push(`${compactNumber(p.views)} views` + (p.views_per_sub ? ` (${Math.round(p.views_per_sub)}× subs)` : ''));
    if (p.channel_age_days != null) bits.push(`channel ${p.channel_age_days} days old`);
    if (p.banger_flop) bits.push(`banger:flop ${p.banger_flop}`);
    return bits.join(' · ');}
  function compactNumber(n) {n = Number(n) || 0; return n >= 1e6 ? `${+(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${+(n / 1e3).toFixed(1)}K` : String(Math.round(n));}
  async function loadIdeas() {
    let list = []; try {list = (await api('/cr-ideas')).ideas || [];} catch (_) {list = [];}
    state.ideas = list; hide('crw-ideas', !list.length); text('crw-ideas-count', list.length ? `(${list.length})` : '');
    const items = list.slice(0, 30).map(i => {const li = el('li', 'crw-idea' + (i.status === 'used' ? ' is-used' : ''));
      li.append(el('strong', '', i.title), el('p', '', ideaLine(i)));
      if (i.twist) li.append(el('p', '', i.twist));
      if (i.risk) li.append(el('p', 'crw-idea-risk', 'Risk: ' + i.risk));
      const p = i.proof || {}; if (/^https:\/\/(youtu\.be|www\.youtube\.com)\//.test(p.video_url || '')) {const a = el('a', '', 'Watch the proof video ↗'); a.href = p.video_url; a.target = '_blank'; a.rel = 'noopener'; const line = el('p'); line.append(a); li.append(line);}
      const row = el('div', 'crw-idea-actions'), use = el('button', 'crw-secondary-button', i.status === 'used' ? 'Use again' : 'Use'), drop = el('button', 'crw-text-button', 'Dismiss');
      use.type = drop.type = 'button'; use.addEventListener('click', () => useIdea(i)); drop.addEventListener('click', () => ideaStatus(i, 'dismissed'));
      row.append(use, drop); li.append(row); return li;});
    $('crw-ideas-list').replaceChildren(...items);
    return list;
  }
  async function ideaStatus(i, status) {try {await api('/cr-ideas/' + encodeURIComponent(i.id), {method: 'POST', body: {status}});} catch (_) {} if (status === 'dismissed') loadIdeas();}
  function useIdea(i) {
    const recipe = i.style ? findRecipe(i.style) : null;
    if (recipe) selectRecipe(recipe);
    setInput('idea', false); $('crw-title').value = i.title || '';
    if (i.minutes && !isShort(state.selected)) {$('crw-minutes').value = String(i.minutes); chooseGroup('[data-minutes]', 'minutes', String(i.minutes));}
    if (i.extra && !$('crw-extra').value.includes(i.extra)) $('crw-extra').value = [$('crw-extra').value.trim(), i.extra].filter(Boolean).join('\n\n');
    save(); summary(); gate(); ideaStatus(i, 'used');
    if ($('crw-ideas')) $('crw-ideas').open = false;
    $('crw-title').focus(); $('crw-title').scrollIntoView({block: 'center'});
  }
  async function start() {
    const draft=restore();
    try {
      // the studio's last check draws the page at once; a fresh one follows in the background
      const [catalog,setup]=await Promise.all([api('/cr-workspace/catalog'),api('/cr-status?cached=1')]);state.catalog=catalog;state.setup=setup;
      if(setup.cached)api('/cr-status').then(fresh=>{state.setup=fresh;gate();autoVerify();checkForUpdate();}).catch(()=>{});
      text('crw-release',setup.local_version?`Studio ${setup.local_version.replace(/^5\.3-admin\./,'')}`:'');
      const narration=setup.narration||{};text('crw-narration-name',narration.voice||'Your configured narrator');text('crw-narration-account',[narration.label||providerName(narration.provider),narration.model_label||friendlyModel(narration.model)].filter(Boolean).join(' · ')||'Uses the voice account selected in Accounts.');text('crw-narration-note',narration.note||'');hide('crw-narration-note',!narration.note);
      const initial=findRecipe(boot.preset?.style||draft.recipe)||findRecipe('documentary')||rows()[0]; if(!initial)throw new Error('No visual recipes are installed. Update this studio from your ChannelRecipe account.');
      if(boot.preset?.features)state.featureDrafts[initial.name]=boot.preset.features;
      selectRecipe(initial,false);chooseGroup('[data-minutes]','minutes',$('crw-minutes').value);updateOptional();await refreshActivity(true);showPage(location.hash.slice(1)||'create',false);schedule();checkForUpdate();autoVerify();refreshCloud();
      loadIdeas().then(list=>{const wanted=new URLSearchParams(location.search).get('idea');const i=wanted&&list.find(x=>x.id===wanted);if(i){useIdea(i);history.replaceState(null,'',location.pathname+location.hash);}});
    }catch(e){error(e.message);text('crw-readiness','The workspace could not finish loading. Keep the launcher open and refresh this page.');}
    finally{gate();}
  }
  for(const b of all('[data-nav]'))b.addEventListener('click',()=>showPage(b.dataset.nav));
  for(const b of all('[data-input-mode]'))b.addEventListener('click',()=>{setInput(b.dataset.inputMode);shortsMode();summary();});
  for(const b of all('[data-narration-mode]'))b.addEventListener('click',()=>setNarration(b.dataset.narrationMode));
  for(const b of all('[data-minutes]'))b.addEventListener('click',()=>{$('crw-minutes').value=b.dataset.minutes;chooseGroup('[data-minutes]','minutes',b.dataset.minutes);summary();save();});
  for(const b of all('[data-seconds]'))b.addEventListener('click',()=>{$('crw-seconds').value=b.dataset.seconds;chooseGroup('[data-seconds]','seconds',b.dataset.seconds);summary();});
  for(const b of all('[data-ranks]'))b.addEventListener('click',()=>{$('crw-ranks').value=b.dataset.ranks;chooseGroup('[data-ranks]','ranks',b.dataset.ranks);summary();});
  $('crw-ranks').addEventListener('input',()=>{chooseGroup('[data-ranks]','ranks',$('crw-ranks').value);summary();});
  $('crw-seconds').addEventListener('input',()=>{chooseGroup('[data-seconds]','seconds',$('crw-seconds').value);summary();});
  $('crw-minutes').addEventListener('input',()=>chooseGroup('[data-minutes]','minutes',$('crw-minutes').value));
  for(const b of all('[data-project-filter]'))b.addEventListener('click',()=>{state.projectFilter=b.dataset.projectFilter;chooseGroup('[data-project-filter]','projectFilter',state.projectFilter);renderProjects();});
  for(const b of all('[data-family]'))b.addEventListener('click',()=>{state.family=b.dataset.family;chooseGroup('[data-family]','family',state.family);gallery();});
  $('crw-form').addEventListener('submit',submit);
  for(const b of all('[data-render-on]'))b.addEventListener('click',()=>{if(b.disabled)return;state.renderOn=b.dataset.renderOn;gate();summary();captionsNote();});
  $('crw-fast-install').addEventListener('click',async()=>{$('crw-fast-install').disabled=true;try{await api('/cr-renderer',{method:'POST',body:{action:'install'}});}catch(e){text('crw-fast-setup-status',e.message);}refreshFast();});
  refreshFast();
  $('crw-form').addEventListener('input',()=>{error('');updateOptional();summary();save();cloudChoice();});
  $('crw-gallery').addEventListener('close',()=>{for(const v of all('#crw-gallery .crw-recipe-clip'))v.cr?.(false);});
  $('crw-summary-thumbs-toggle').addEventListener('click',()=>{$('crw-thumbnails').checked=!checked('crw-thumbnails');updateOptional();summary();save();});
  $('crw-captions').addEventListener('change',()=>{if(state.selected)state.captionsDrafts[state.selected.name]=checked('crw-captions');captionsNote();});
  // the language chosen is kept as Studio's default for the next videos (any recipe); taken on its first event, before
  // the form's own refresh (which starts the picker at the kept choice) sees it
  $('crw-language').addEventListener('input',()=>{if(!$('crw-language').disabled)state.language=$('crw-language').value||'en';});
  $('crw-language').addEventListener('change',async()=>{if($('crw-language').disabled)return;state.language=$('crw-language').value||'en';summary();cloudChoice();
    try{await api('/cr-workspace/language',{method:'POST',body:{language:state.language}});}catch(e){toast(e.message);}});
  // the frame check's switch is Studio's own setting: kept for every coded style's new videos
  $('crw-frame-check').addEventListener('change',async()=>{const on=checked('crw-frame-check');
    for(const row of state.catalog?.channels||[])if(row.frame_check)row.frame_check.on=on;
    try{await api('/cr-workspace/frame-check',{method:'POST',body:{on}});}catch(e){toast(e.message);}summary();});
  $('crw-form').addEventListener('change',()=>{updateOptional();summary();save();cloudChoice();});
  $('crw-recipe-open').addEventListener('click',openGallery);$('crw-styles-browse').addEventListener('click',openGallery);
  $('crw-gallery-search').addEventListener('input',gallery);$('crw-gallery-close').addEventListener('click',()=>{$('crw-gallery').close();$('crw-recipe-open').focus();});
  $('crw-detail-use').addEventListener('click',()=>{if(state.inspected){selectRecipe(state.inspected);$('crw-gallery').close();showPage('create');$('crw-recipe-open').focus();}});
  // a vertical Short gets a tall player (it was a 16:9 box with the Short small in its middle)
  $('crw-output-video').addEventListener('loadedmetadata',()=>{const v=$('crw-output-video');v.classList.toggle('is-tall',v.videoHeight>v.videoWidth*1.1);});
  $('crw-output-video').addEventListener('emptied',()=>$('crw-output-video').classList.remove('is-tall'));
  $('crw-output-close').addEventListener('click',()=>{$('crw-output-video').pause();$('crw-output').close();});
  wireTrim();
  $('crw-output').addEventListener('close',()=>{stopPreview();hide('crw-trim',true);$('crw-output-video').pause();$('crw-output-video').removeAttribute('src');$('crw-output-video').load();});
  $('crw-output-reveal').addEventListener('click',async()=>{if(!state.currentOutput)return;try{await api(`/api/reveal/${encoded(state.currentOutput.slug)}`,{method:'POST',body:{}});text('crw-output-message','The video folder is open on this computer.');}catch(e){text('crw-output-message',e.message);}});
  $('crw-projects-refresh').addEventListener('click',()=>{refreshActivity(true);claudeOverall();});
  $('crw-delete-confirm').addEventListener('click',confirmDelete);
  for(const id of ['crw-delete-cancel','crw-delete-close'])$(id).addEventListener('click',()=>$('crw-delete').close());
  $('crw-delete').addEventListener('close',()=>{state.deleting=null;});
  $('crw-progress-cancel').addEventListener('click',async()=>{const b=$('crw-progress-cancel');if(!b.dataset.run||!state.openJob)return;b.disabled=true;try{await api(`/cr-video/${encoded(state.openJob)}/cancel`,{method:'POST',body:{run_id:b.dataset.run}});toast('Cancellation requested. Completed work stays saved.');await refreshActivity();}catch(e){text('crw-progress-note',e.message);}});
  $('crw-presenter-add').addEventListener('click',async()=>{const file=$('crw-presenter-photo').files[0];if(!file){text('crw-presenter-status','Choose a photo of your presenter.');return;}state.uploading=true;gate();text('crw-presenter-status','Adding your presenter…');const form=new FormData();form.append('file',file);form.append('name',$('crw-presenter-name').value);form.append('gender',$('crw-presenter-gender').value);form.append('persona',$('crw-presenter-persona').value);try{const result=await api('/cr-workspace/presenter',{method:'POST',body:form});const row=result.presenter;const o=el('option','',row.name||row.id);o.value=row.id;$('crw-avatar-id').prepend(o);$('crw-avatar-id').value=row.id;text('crw-presenter-status',`${row.name} is ready to present.`);}catch(e){text('crw-presenter-status',e.message);}finally{state.uploading=false;gate();}});
  $('crw-character').addEventListener('input',()=>{characterView();summary();});
  $('crw-character-image').addEventListener('change',()=>{const row=(state.characters||[]).find(x=>x.rel===$('crw-character-image').value);if(row&&row.text)$('crw-character').value=row.text;else if(!row)$('crw-character').value=castOf(state.selected);characterView();summary();});
  $('crw-character-draw').addEventListener('click',async()=>{const words=$('crw-character').value.trim();if(!words||!state.selected)return;state.drawing=true;gate();characterView('Drawing your character in this recipe’s style. This takes about a minute…');try{const result=await api('/cr-workspace/character/draw',{method:'POST',body:{style:state.selected.name,description:words}});addCharacter(result.character);state.drawing=false;characterView('Your character is drawn. They appear in every picture of this video.');}catch(e){state.drawing=false;characterView(e.message);}summary();gate();});
  $('crw-character-file').addEventListener('change',async()=>{const file=$('crw-character-file').files[0];if(!file)return;state.uploading=true;gate();characterView('Saving your character…');const form=new FormData();form.append('file',file);if(characterChanged())form.append('description',$('crw-character').value.trim());try{const result=await api('/cr-workspace/character',{method:'POST',body:form});addCharacter(result.character);characterView('Your picture is the character in every picture of this video.');}catch(e){characterView(e.message);}finally{state.uploading=false;$('crw-character-file').value='';summary();gate();}});
  $('crw-pictures').addEventListener('input',()=>{showPictures();summary();});
  $('crw-cta-on').addEventListener('change',()=>{hide('crw-cta-fields',!checked('crw-cta-on'));save();});
  $('crw-cta-image').addEventListener('change',async()=>{const file=$('crw-cta-image').files[0];if(!file)return;state.uploading=true;gate();text('crw-cta-status','Saving your picture…');const form=new FormData();form.append('file',file);try{const result=await api('/cr-workspace/cta-image',{method:'POST',body:form});state.ctaImage=result.image;text('crw-cta-status','Your picture is on the card.');}catch(e){state.ctaImage='';text('crw-cta-status',e.message);}finally{state.uploading=false;gate();}});
  $('crw-panels-recent').addEventListener('change',()=>{showPanels((state.panelSets||[]).find(s=>s.id===$('crw-panels-recent').value));});
  $('crw-panels-file').addEventListener('change',async()=>{const files=[...$('crw-panels-file').files];if(!files.length)return;state.uploading=true;gate();text('crw-panels-status',`Saving ${files.length} file${files.length>1?'s':''}…`);const form=new FormData();for(const f of files)form.append('files',f);try{const result=await api('/cr-workspace/panels',{method:'POST',body:form});showPanels(result.panels);}catch(e){text('crw-panels-status',e.message);}finally{state.uploading=false;$('crw-panels-file').value='';gate();}});
  $('crw-audio-recent').addEventListener('change',()=>{state.audio=$('crw-audio-recent').value;$('crw-audio-player').src=`/api/voiceover/${encoded(state.audio)}`;hide('crw-audio-player',!state.audio);summary();gate();});
  $('crw-audio-file').addEventListener('change',async()=>{const file=$('crw-audio-file').files[0];if(!file)return;state.uploading=true;gate();text('crw-audio-status','Saving your narration recording…');const form=new FormData();form.append('file',file);try{const result=await api('/api/voiceover',{method:'POST',body:form});state.audio=result.voiceover.id;$('crw-audio-player').src=`/api/voiceover/${encoded(state.audio)}`;hide('crw-audio-player',false);text('crw-audio-status',`${result.voiceover.name} · ${Math.round(result.voiceover.seconds)} seconds`);}catch(e){text('crw-audio-status',e.message);}finally{state.uploading=false;summary();gate();}});
  for(const detail of all('details'))detail.addEventListener('toggle',()=>{if(detail.open&&detail.querySelector('#crw-character'))optionalAccounts();});
  window.addEventListener('hashchange',()=>showPage(location.hash.slice(1)||'create',false));
  document.addEventListener('visibilitychange',schedule);
  if(!posterObserver)window.addEventListener('scroll',visiblePosters,{passive:true});
  window.CR_WORKSPACE_CLIENT={payload,selectRecipe,featureValues,api,state};


  async function copyDiagnostics(button,status){
 const label=button.textContent;button.disabled=true;button.textContent='Copying…';
 try{const response=await fetch('/cr-diagnostics',{headers:{'X-CR-Local-Token':boot.token||''},cache:'no-store'});if(!response.ok)throw Error('Refresh this page and try again.');const text=await response.text();
  try{await navigator.clipboard.writeText(text);}catch(_){const area=document.createElement('textarea');area.value=text;document.body.append(area);area.select();document.execCommand('copy');area.remove();}
  status.textContent='Copied. Paste it in Discord #help with a screenshot of what you see.';}
 catch(error){status.textContent=error.message;}
 finally{button.disabled=false;button.textContent=label;}
}
  $('crw-copy-diagnostics').addEventListener('click', () => copyDiagnostics($('crw-copy-diagnostics'), $('crw-diagnostics-status')));

  // Narration voice picker: hear a voice, then choose it for your next videos.
  const VOICE_STYLES = {Zephyr:'Bright',Puck:'Upbeat',Charon:'Informative',Kore:'Firm',Fenrir:'Excitable',Leda:'Youthful',Orus:'Firm',Aoede:'Breezy',Callirrhoe:'Easy-going',Autonoe:'Bright',Enceladus:'Breathy',Iapetus:'Clear',Umbriel:'Easy-going',Algieba:'Smooth',Despina:'Smooth',Erinome:'Clear',Algenib:'Gravelly',Rasalgethi:'Informative',Laomedeia:'Upbeat',Achernar:'Soft',Alnilam:'Firm',Schedar:'Even',Gacrux:'Mature',Pulcherrima:'Forward',Achird:'Friendly',Zubenelgenubi:'Casual',Vindemiatrix:'Gentle',Sadachbia:'Lively',Sadaltager:'Knowledgeable',Sulafat:'Warm'};
  const voices = {data: null, previews: new Set(), playing: null};
  function sharedSample(name) {const samples = state.setup?.account?.voice_samples?.[voices.data?.model] || {}; return samples[name] || '';}
  // What a voice sounds like: its tone (the classic Gemini voices) and the use case Kie files it under.
  const voiceAbout = name => [VOICE_STYLES[name], voices.data?.groups?.[name]].filter(Boolean).join(' · ');
  // A voice model with no list to browse (a voice ID on that account): typed here, never a trip to Setup.
  function renderVoiceId() {
    const list = $('crw-voices-list'), row = el('div', 'crw-voice-row'), input = el('input');
    list.replaceChildren(); input.type = 'text'; input.maxLength = 100; input.id = 'crw-voices-id';
    input.placeholder = 'Paste a voice ID, or leave it for ' + (voices.data.default_voice || 'the default voice');
    input.setAttribute('aria-label', 'Voice ID'); input.value = voices.data.voice || '';
    const use = el('button', 'crw-primary-button', 'Use'); use.type = 'button';
    use.addEventListener('click', () => chooseVoice(input.value.trim() || voices.data.default_voice, use));
    row.append(input, use); list.append(row);
  }
  function renderVoices() {
    const list = $('crw-voices-list'), query = $('crw-voices-search').value.trim().toLowerCase(), data = voices.data;
    if (!data.voices.length) {renderVoiceId(); return;}
    list.replaceChildren();
    const names = data.voices.filter(name => !query || name.toLowerCase().includes(query) || voiceAbout(name).toLowerCase().includes(query));
    const ordered = [data.voice, ...names.filter(name => name !== data.voice && VOICE_STYLES[name]), ...names.filter(name => name !== data.voice && !VOICE_STYLES[name])].filter(name => names.includes(name));
    for (const name of ordered) {
      const row = el('div', 'crw-voice-row' + (name === data.voice ? ' is-current' : '')); row.setAttribute('role', 'listitem');
      const play = el('button', 'crw-secondary-button crw-voice-play', '▶'); play.type = 'button'; play.setAttribute('aria-label', 'Preview ' + name); play.addEventListener('click', () => previewVoice(name, play));
      const copy = el('div'); copy.append(el('strong', '', name), el('span', '', voiceAbout(name) || 'Gemini voice'));
      row.append(play, copy);
      if (name === data.voice) row.append(el('span', 'crw-voice-badge', 'Selected'));
      else {const use = el('button', 'crw-primary-button', 'Use'); use.type = 'button'; use.addEventListener('click', () => chooseVoice(name, use)); row.append(use);}
      list.append(row);
    }
    if (!ordered.length) list.append(el('p', 'crw-voices-note', 'No voices match that search.'));
  }
  // ElevenLabs or Fish Audio connected directly (cr_voice_library, cr_fish): the creator's own voices and the
  // provider's shared library, each with its own free sample where it has one, kept per recipe. A fish.audio voice
  // link pasted in the search box finds that voice. The media-hub picker above is unchanged.
  const library = {source: 'mine', rows: [], timer: null};
  async function loadLibrary() {
    const q = $('crw-voices-search').value.trim(), source = library.source;
    text('crw-voices-status', 'Loading voices…');
    try {const r = await api(`/cr-voices/library?source=${source}&search=${encodeURIComponent(q)}`);
      if (source !== library.source) return;                   // a newer tab or search answered first
      library.rows = r.voices || []; text('crw-voices-status', r.note || '');}
    catch (e) {library.rows = []; text('crw-voices-status', e.message);}
    renderLibrary();
  }
  function renderLibrary() {
    const list = $('crw-voices-list'), data = voices.data, audio = $('crw-voices-audio');
    list.replaceChildren();
    for (const v of library.rows) {
      const current = v.id === data.voice_id;
      const row = el('div', 'crw-voice-row' + (current ? ' is-current' : '')); row.setAttribute('role', 'listitem');
      const play = el('button', 'crw-secondary-button crw-voice-play', '▶'); play.type = 'button'; play.setAttribute('aria-label', 'Preview ' + v.name); play.disabled = !v.preview;
      play.addEventListener('click', () => {if (voices.playing === v.id && !audio.paused) {audio.pause(); return;}
        voices.playing = v.id; audio.src = v.preview; audio.play().catch(() => text('crw-voices-status', 'Press ▶ again to play.'));});
      const copy = el('div'); copy.append(el('strong', '', v.name), el('span', '', [v.gender, v.accent, v.age, v.description].filter(Boolean).join(' · ') || `${data.provider_label || 'ElevenLabs'} voice`));
      row.append(play, copy);
      if (current) row.append(el('span', 'crw-voice-badge', 'Selected'));
      else {const use = el('button', 'crw-primary-button', 'Use'); use.type = 'button'; use.addEventListener('click', () => chooseLibraryVoice(v, use)); row.append(use);}
      list.append(row);
    }
    if (!library.rows.length) list.append(el('p', 'crw-voices-note', library.source === 'mine'
      ? `No voices on your ${data.provider_label || 'ElevenLabs'} account match. Try the Voice library.` : 'No voices match that search.'));
  }
  async function chooseLibraryVoice(v, button) {
    button.disabled = true;
    try {
      const result = await api('/cr-voices/select', {method: 'POST', body: {voice_id: v.id, name: v.name, gender: v.gender, mine: !!v.mine, style: voices.data.style}});
      voices.data.voice = v.name; voices.data.voice_id = v.id; if (state.setup?.narration) state.setup.narration.voice = v.name;
      text('crw-narration-name', v.name); text('crw-voices-status', result.message); renderLibrary(); summary();
    } catch (e) {text('crw-voices-status', e.message); button.disabled = false;}
  }
  for (const b of all('[data-voice-source]')) b.addEventListener('click', () => {library.source = b.dataset.voiceSource; chooseGroup('[data-voice-source]', 'voiceSource', library.source); loadLibrary();});
  async function openVoices() {
    text('crw-voices-status', ''); $('crw-voices-search').value = '';
    try {voices.data = await api('/cr-voices?style=' + encodeURIComponent(state.selected?.name || ''));} catch (e) {error(e.message); return;}
    if (!voices.data.connected) {error('Connect a voice account in Setup & accounts first.'); return;}
    $('crw-voices-sources').hidden = !voices.data.library; $('crw-voices-search').hidden = false;
    if (voices.data.library) {
      if (!voices.data.style) {error('Choose a recipe first, then its voice.'); return;}
      text('crw-voices-sub', `${voices.data.provider_label || 'ElevenLabs'} · for ${state.selected?.label || state.selected?.name || 'this recipe'}`);
      text('crw-voices-note', [voices.data.provider === 'fish' ? voices.data.note : '', 'Press ▶ to hear a voice (free). Your choice is kept for this recipe.'].filter(Boolean).join(' '));
      library.source = 'mine'; chooseGroup('[data-voice-source]', 'voiceSource', 'mine');
      $('crw-voices').showModal(); $('crw-voices-search').focus(); await loadLibrary(); return;
    }
    voices.previews = new Set(voices.data.previews || []);
    const listed = voices.data.voices.length, gemini = /^google\/gemini-/.test(voices.data.model || '');
    $('crw-voices-search').hidden = !listed;
    text('crw-voices-sub', `${voices.data.model_label} on ${voices.data.provider_label}` + (listed ? ` · ${listed} voices` : ''));
    const shared = Object.keys(state.setup?.account?.voice_samples?.[voices.data.model] || {}).length;
    const hear = !listed ? `This voice model has no list to browse: paste a voice ID from your ${voices.data.provider_label} account.`
      : shared ? 'Press ▶ to hear a voice (free: ChannelRecipe\'s own sample of each voice).'
      : gemini ? `Press ▶ to hear a voice (free: ChannelRecipe's own sample of each voice; if it can't be fetched, Studio asks before making one with your ${voices.data.provider_label} balance).`
      : `Press ▶ to hear a voice. The first play of each voice makes a short sample with your ${voices.data.provider_label} account (a tiny amount of your balance); after that it replays free.`;
    text('crw-voices-note', [voices.data.note, hear].filter(Boolean).join(' '));
    renderVoices(); $('crw-voices').showModal(); (listed ? $('crw-voices-search') : $('crw-voices-id'))?.focus();
  }
  // A free sample first (ChannelRecipe's own); when none can be fetched, a sample on the creator's balance is made only
  // after they press the button that names its cost, and only for that voice.
  async function previewVoice(name, button, confirmPaid = false) {
    const audio = $('crw-voices-audio');
    if (voices.playing === name && !audio.paused) {audio.pause(); return;}
    let url = sharedSample(name) || (voices.previews.has(name) ? '/cr-voices/sample/' + encodeURIComponent(name) : '');
    if (!url) {
      button.classList.add('is-loading'); button.disabled = true; text('crw-voices-status', `Getting a short ${name} sample…`);
      try {const made = await api('/cr-voices/preview', {method: 'POST', body: confirmPaid ? {voice: name, confirm_paid: true} : {voice: name}});
        if (made.needs_paid) {askPaidSample(name, button, made); return;}
        url = made.url; voices.previews.add(name);
        text('crw-voices-status', made.paid ? `Made a short ${name} sample with your ${voices.data.provider_label} balance; it replays free from now on.` : '');}
      catch (e) {text('crw-voices-status', e.message); return;}
      finally {button.classList.remove('is-loading'); button.disabled = false;}
    }
    voices.playing = name; audio.src = url; audio.play().catch(() => text('crw-voices-status', 'Press ▶ again to play.'));
  }
  function askPaidSample(name, button, made) {
    const status = $('crw-voices-status'), yes = el('button', 'crw-secondary-button', `Make the ${name} sample`);
    yes.type = 'button'; yes.dataset.paidSample = name;
    yes.addEventListener('click', () => {status.replaceChildren(); previewVoice(name, button, true);});
    status.replaceChildren(el('span', '', (made.message || 'Free sample unavailable: make one with your balance?') + ' '), yes);
  }
  async function chooseVoice(name, button) {
    button.disabled = true;
    try {
      const own = voices.data.style_voice && state.selected?.narrator;
      const result = await api('/cr-voices/select', {method: 'POST', body: own ? {voice: name, style: state.selected.name} : {voice: name}});
      voices.data.voice = name; if (own) state.selected.narrator = name; else if (state.setup?.narration) state.setup.narration.voice = name;
      text('crw-voices-status', result.message); renderVoices(); summary();
    } catch (e) {text('crw-voices-status', e.message); button.disabled = false;}
  }
  $('crw-voice-open').addEventListener('click', openVoices);
  $('crw-voices-search').addEventListener('input', () => {if (voices.data?.library) {clearTimeout(library.timer); library.timer = setTimeout(loadLibrary, 350);} else renderVoices();});
  $('crw-voices-close').addEventListener('click', () => $('crw-voices').close());
  $('crw-voices').addEventListener('close', () => $('crw-voices-audio').pause());

  // Updates are optional and explained. A banner offers them, the Discord
  // links mention them once (the fix may already be out), and Update now
  // downloads only what changed, then restarts Studio when nothing is running.
  const updates = {timer: null, from: 0, discordShown: false, status: null};
  function buildNumber(value) {const m = String(value || '').match(/(\d+)$/); return m ? Number(m[1]) : 0;}
  function pendingUpdate() {
    const s = state.setup || {}, local = buildNumber(s.local_version), remote = buildNumber(s.account?.version);
    if (!local || remote <= local) return null;
    return {local, remote, entries: (s.account?.changelog || []).filter(e => Number(e.build) > local)};
  }
  function laterKey(info) {return 'crw-update-later-' + info.remote;}
  // New videos need the Studio release your account offers (each project pins it); a project already running
  // finishes on this one. While an update is required the banner stays, so Update now is always one click away.
  const mustUpdate = () => (state.setup?.readiness?.checks || []).some(c => c.key === 'release' && !c.ready);
  function dismissed(info) {if (mustUpdate()) return false; try {return localStorage.getItem(laterKey(info)) === '1';} catch (_) {return false;}}
  function showWhatsNew(mode) {
    const info = pendingUpdate(); if (!info) return false;
    const list = $('crw-whatsnew-list'); list.replaceChildren();
    for (const entry of info.entries) {const section = el('section'); section.append(el('h3', '', `Studio ${entry.build} · ${entry.title || 'Improvements'}`)); const ul = el('ul'); for (const item of entry.items || []) {const m = /^(New|Improved|Fixed):\s*/.exec(item); const li = el('li'); if (m) {li.className = 'crw-tagged'; li.append(el('span', `crw-tag crw-tag-${m[1].toLowerCase()}`, m[1]), document.createTextNode(item.slice(m[0].length)));} else li.textContent = item; ul.append(li);} section.append(ul); list.append(section);}
    if (!info.entries.length) list.append(el('p', 'crw-whatsnew-note', 'Fixes and improvements.'));
    text('crw-whatsnew-title', mode === 'discord' ? `Before you ask: Studio ${info.remote} is out` : `What’s new in Studio ${info.remote}`);
    text('crw-whatsnew-note', mode === 'discord' ? 'Your issue may already be fixed. Updating takes about a minute and keeps your projects, accounts and styles.' : 'Updating takes about a minute. Your projects, accounts and styles stay as they are, and your current version keeps working if you wait.');
    hide('crw-whatsnew-discord', mode !== 'discord');
    $('crw-whatsnew').showModal(); return true;
  }
  function updateBanner(status) {
    const box = $('crw-update'), info = pendingUpdate(); updates.status = status || updates.status;
    const s = updates.status || {state: 'idle'};
    if (!info && !['restarting', 'staged'].includes(s.state)) {box.hidden = true; return;}
    box.replaceChildren(); const copy = el('div', ''); box.append(copy);
    const button = (label, cls, handler) => {const b = el('button', cls, label); b.type = 'button'; b.addEventListener('click', handler); box.append(b); return b;};
    if (s.state === 'downloading') {
      copy.append(el('strong', '', 'Downloading the update…'), el('span', '', s.total ? `${Math.round(100 * s.done / s.total)}% · only the files that changed` : 'Finding the files that changed'));
      const bar = el('progress'); bar.max = s.total || 1; bar.value = s.done || 0; if (!s.total) bar.removeAttribute('value'); copy.append(bar);
    } else if (s.state === 'staged') {
      copy.append(el('strong', '', 'The update is ready'), el('span', '', 'Restart Studio to finish. It takes a few seconds and this page reloads by itself.'));
      button('Restart now', 'crw-primary-button', restartForUpdate);
    } else if (s.state === 'restarting') {
      copy.append(el('strong', '', 'Restarting Studio…'), el('span', '', 'This page reloads by itself in a few seconds.'));
    } else if (s.state === 'failed') {
      copy.append(el('strong', '', 'The update didn’t finish'), el('span', '', s.message || 'Try again in a moment.'));
      button('Try again', 'crw-secondary-button', startUpdate);
    } else {
      if (dismissed(info)) {box.hidden = true; return;}
      const first = info.entries[0];
      copy.append(el('strong', '', `Studio ${info.remote} is available`), el('span', '', (first ? `${first.title}${info.entries.length > 1 ? ` and ${info.entries.length - 1} more update${info.entries.length > 2 ? 's' : ''}` : ''}.` : 'Fixes and improvements.') + (mustUpdate() ? ' Update to keep making new videos; your projects and settings stay.' : ' It takes a minute and keeps your projects and settings.')));
      button('What’s new', 'crw-secondary-button', () => showWhatsNew('news'));
      button('Update now', 'crw-primary-button', startUpdate);
      const close = button('×', 'crw-icon-button', () => {try {localStorage.setItem(laterKey(info), '1');} catch (_) {} box.hidden = true;}); close.setAttribute('aria-label', 'Remind me later');
    }
    box.hidden = false;
  }
  async function pollUpdate() {
    clearTimeout(updates.timer);
    try {const s = await api('/cr-update'); updateBanner(s); if (s.state === 'downloading') updates.timer = setTimeout(pollUpdate, 1000);} catch (_) {}
  }
  async function startUpdate() {
    if ($('crw-whatsnew').open) $('crw-whatsnew').close();
    try {updateBanner(await api('/cr-update/download', {method: 'POST', body: {}}));} catch (e) {updateBanner({state: 'failed', message: e.message});}
    pollUpdate();
  }
  async function restartForUpdate() {
    updates.from = buildNumber(state.setup?.local_version);
    try {updateBanner(await api('/cr-update/restart', {method: 'POST', body: {}})); setTimeout(waitForRestart, 3000);}
    catch (e) {updateBanner({...updates.status, state: 'staged'}); error(e.message);}
  }
  async function waitForRestart() {
    try {
      const response = await fetch('/cr-status', {cache: 'no-store'});
      if (response.ok) {const s = await response.json(); if (buildNumber(s.local_version) > updates.from) {try {sessionStorage.setItem('crw-updated', String(buildNumber(s.local_version)));} catch (_) {} location.reload(); return;}}
    } catch (_) {}
    setTimeout(waitForRestart, 1500);
  }
  function announceUpdated() {
    let build = ''; try {build = sessionStorage.getItem('crw-updated') || ''; sessionStorage.removeItem('crw-updated');} catch (_) {}
    if (!build) return;
    const box = $('crw-finished'); box.replaceChildren();
    const copy = el('div', ''); copy.append(el('strong', '', `Updated to Studio ${build}`), el('span', '', 'Your projects, accounts and styles are just as you left them.'));
    const close = el('button', 'crw-icon-button', '×'); close.type = 'button'; close.setAttribute('aria-label', 'Dismiss'); close.addEventListener('click', () => {box.hidden = true;});
    box.append(copy, close); box.hidden = false;
  }
  async function checkForUpdate() {
    announceUpdated();
    if (!pendingUpdate()) return;
    try {updateBanner(await api('/cr-update'));} catch (_) {updateBanner({state: 'idle'});}
    if (updates.status?.state === 'downloading') pollUpdate();
  }
  $('crw-whatsnew-update').addEventListener('click', startUpdate);
  $('crw-whatsnew-later').addEventListener('click', () => $('crw-whatsnew').close());
  $('crw-whatsnew-close').addEventListener('click', () => $('crw-whatsnew').close());
  document.addEventListener('click', event => {
    const link = event.target.closest('a[data-discord]');
    if (!link || link.dataset.discord === 'finished-banner' || updates.discordShown || !pendingUpdate()) return;
    updates.discordShown = true; event.preventDefault(); showWhatsNew('discord');
  }, true);
  start();
})();
