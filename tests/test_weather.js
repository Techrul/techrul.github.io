"use strict";
//   node tests/test_weather.js          made-up forecasts, no internet
//   node tests/test_weather.js --live   also asks Open-Meteo for real ones, to notice if its answers ever change shape
const assert = require("assert"), W = require("../site/weather/weather.js");

function fake(o = {}) {
  const time = [], day = i => new Date(Date.UTC(2026, 11, 22 + i)).toISOString().slice(0, 10), days = [...Array(7).keys()].map(day);
  for (const d of days) for (let h = 0; h < 24; h++) time.push(`${d}T${String(h).padStart(2, "0")}:00`);
  const fill = v => time.map((t, i) => typeof v === "function" ? v(i) : v), d7 = v => days.map((_, i) => typeof v === "function" ? v(i) : v);
  return {current: {time: "2026-12-22T14:15", temperature_2m: 7, apparent_temperature: 4, relative_humidity_2m: 80, is_day: 1, precipitation: 0, weather_code: 3, wind_speed_10m: 20, wind_direction_10m: 225, wind_gusts_10m: 40, ...o.current},
    hourly: {time, wind_gusts_10m: fill(o.gust || 40), temperature_2m: fill(5), precipitation_probability: fill(o.prob || 0), precipitation: fill(o.mm || 0), weather_code: fill(o.code ?? 3), is_day: fill(i => +(i % 24 > 7 && i % 24 < 16))},
    daily: {time: days, weather_code: d7(o.dcode ?? 3), temperature_2m_max: d7(o.max || 8), temperature_2m_min: d7(2), precipitation_sum: d7(o.sum || 0), precipitation_probability_max: d7(o.dprob || 0), uv_index_max: d7(1),
      sunrise: days.map(d => d + "T08:04"), sunset: days.map(d => d + "T15:53"), daylight_duration: d7(28140)}};
}
const say = (o, h12) => W.headline(W.model(fake(o)), h12);
const from = (a, b) => i => i > a && i <= b;  // rain between these hours (figures cover the hour before)

// hours start now, and rain is moved to the hour it falls in
const m = W.model(fake({mm: i => +from(17, 19)(i), prob: i => from(17, 19)(i) ? 80 : 0}));
assert.strictEqual(m.hours[0].time, "2026-12-22T14:00");
assert.deepStrictEqual(m.hours.filter(h => h.mm).map(h => h.time.slice(11)), ["17:00", "18:00"]);
assert.strictEqual(m.days[0].name, "Today"); assert.strictEqual(m.days[1].name, "Wed");
// headline
assert.strictEqual(say(), "Dry for the next 24 hours");
assert.strictEqual(say({prob: 30}), "Probably dry for the next 24 hours (30% chance of rain at most)");
assert.strictEqual(say({mm: i => +from(17, 19)(i), prob: 80, code: 61}), "Rain likely from about 17:00");
assert.strictEqual(say({mm: i => +from(17, 19)(i), prob: 80, code: 73}, true), "Snow likely from about 5 pm");
assert.strictEqual(say({mm: i => +from(14, 19)(i), prob: 80}), "Rain likely within the hour");
assert.strictEqual(say({mm: i => +from(33, 35)(i), prob: 80}), "Rain likely from about 09:00 tomorrow");
assert.strictEqual(say({mm: i => +from(10, 18)(i), prob: 80, current: {weather_code: 61, precipitation: 0.4}}), "Rain until about 18:00");
assert.strictEqual(say({mm: 1, prob: 90, current: {weather_code: 95, precipitation: 2}}), "Thunderstorms for the next 24 hours");
// a dry day with one drizzly hour shows the sky, a wet one shows the rain
assert.strictEqual(W.model(fake({dcode: 51, sum: 0.1, dprob: 20, code: 1})).days[1].code, 1);
assert.strictEqual(W.model(fake({dcode: 63, sum: 6, dprob: 90, code: 3})).days[1].code, 63);
// extras
assert.deepStrictEqual(W.extras(W.model(fake({gust: 80, max: i => 8 + 4 * i})), "uk"), ["Gusts up to 50 mph in the next 12 hours", "Tomorrow is 4° warmer"]);
assert.deepStrictEqual(W.extras(W.model(fake()), "metric"), ["Tomorrow is about the same temperature"]);
// words
assert.deepStrictEqual([W.code(0, true).text, W.code(0).text, W.code(1234).text], ["Sunny", "Clear", "Unknown"]);
// units
assert.deepStrictEqual([W.temp(-0.3, "metric"), W.temp(20, "us"), W.temp(null, "uk")], ["0°", "68°", "–"]);
assert.deepStrictEqual([W.wind(100, "metric"), W.wind(100, "uk"), W.rain(0, "us"), W.rain(0.1, "us"), W.rain(25.4, "us"), W.rain(3.24, "uk")], ["100 km/h", "62 mph", "0 in", "<0.01 in", "1.00 in", "3.2 mm"]);
assert.deepStrictEqual([0, 224, 350].map(W.compass), ["N", "SW", "N"]);
assert.deepStrictEqual(["T00:00", "T12:30", "T15:53"].map(t => W.clock("2026-12-22" + t, true)), ["12 am", "12:30 pm", "3:53 pm"]);
assert.deepStrictEqual([2.4, 5.6, 11].map(W.uvWord), ["Low", "High", "Extreme"]);
// air quality: European scale only where the European model answers
assert.strictEqual(W.air({current: {european_aqi: 35, us_aqi: 60, grass_pollen: 12.4, birch_pollen: 0}}).pollen, "Grass pollen: 12 grains/m³");
assert.strictEqual(W.air({current: {european_aqi: 35, us_aqi: 60, grass_pollen: null}}).scale, "US index");
assert.strictEqual(W.air({current: {european_aqi: null, us_aqi: null}}), null);
// links
const p = {lat: 51.51, lon: -0.13, name: "London, <b>"};
assert.deepStrictEqual(W.fromHash(W.toHash(p)), {...p, sub: ""});
for (const bad of ["", "#x", "#99,0,Nope", "#1,999", "#1,2x"]) assert.strictEqual(W.fromHash(bad), null);
assert.strictEqual(W.fromHash("#1,2,%E0%A4%A").name, "1, 2");
console.log("weather ok");

if (process.argv.includes("--live")) (async () => {
  const get = async u => { const r = await fetch(u, {headers: {Origin: "https://techrul.github.io"}}); assert(r.ok, `${r.status} ${u}`); assert(["*", "https://techrul.github.io"].includes(r.headers.get("access-control-allow-origin")), "browsers may not read " + u); return r.json(); };
  for (const q of ["London", "New York", "Tromsø", "Kathmandu", "SW1A"]) {
    const s = await get(W.searchUrl(q)); assert(s.results && s.results.length, "no results for " + q);
    const at = W.place(s.results[0]), f = await get(W.forecastUrl(at.lat, at.lon)), a = W.air(await get(W.airUrl(at.lat, at.lon))), m = W.model(f);
    assert.strictEqual(m.days.length, 7); assert(m.hours.length > 140, "hours: " + m.hours.length);
    for (const k of ["temp", "feels", "humidity", "code", "wind", "from", "gust"]) assert(Number.isFinite(m.now[k]), `${q}: ${k} is ${m.now[k]}`);
    for (const h of m.hours.slice(0, 48)) for (const k of ["temp", "prob", "mm", "code", "gust"]) assert(Number.isFinite(h[k]), `${q}: ${h.time} ${k} is ${h[k]}`);
    for (const d of m.days) for (const k of ["max", "min", "mm", "prob", "uv", "light"]) assert(Number.isFinite(d[k]), `${q}: ${d.date} ${k} is ${d[k]}`);
    assert(/^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(m.days[0].sunrise)); assert(a, q + ": no air quality");
    console.log(`${at.name} (${at.sub}) ${m.now.time}: ${W.temp(m.now.temp)} ${W.code(m.now.code).text}. ${W.headline(m)}. ${W.extras(m, "metric").join(". ")}. Air ${a.value} ${a.word} (${a.scale}) ${a.pollen} Sun ${m.days[0].sunrise.slice(11)}-${m.days[0].sunset.slice(11)} ${m.days[0].light}`);
  }
})().catch(e => { console.error(`::error::${e.message}`); process.exit(1); });
