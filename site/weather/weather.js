"use strict";
// Weather: turns Open-Meteo's answers into what the page shows. Pure functions, used by index.html and the tests.
// Everything is fetched in metric and converted here, so switching units doesn't need another request.
(function (root) {
  // WMO weather codes -> [words, icon]
  var CODES = {
    0: ["Clear", "clear"], 1: ["Mostly clear", "clear"], 2: ["Partly cloudy", "partly"], 3: ["Cloudy", "cloud"],
    45: ["Fog", "fog"], 48: ["Freezing fog", "fog"],
    51: ["Light drizzle", "drizzle"], 53: ["Drizzle", "drizzle"], 55: ["Heavy drizzle", "drizzle"],
    56: ["Freezing drizzle", "sleet"], 57: ["Freezing drizzle", "sleet"],
    61: ["Light rain", "rain"], 63: ["Rain", "rain"], 65: ["Heavy rain", "rain"],
    66: ["Freezing rain", "sleet"], 67: ["Heavy freezing rain", "sleet"],
    71: ["Light snow", "snow"], 73: ["Snow", "snow"], 75: ["Heavy snow", "snow"], 77: ["Snow grains", "snow"],
    80: ["Light showers", "rain"], 81: ["Showers", "rain"], 82: ["Heavy showers", "rain"],
    85: ["Snow showers", "snow"], 86: ["Heavy snow showers", "snow"],
    95: ["Thunderstorm", "storm"], 96: ["Thunderstorm with hail", "storm"], 97: ["Heavy thunderstorm", "storm"], 99: ["Thunderstorm with hail", "storm"]
  };
  var SUNNY = {0: "Sunny", 1: "Mostly sunny"};
  function code(c, day) { var x = CODES[c]; return x ? {text: day && SUNNY[c] || x[0], icon: x[1]} : {text: "Unknown", icon: "cloud"}; }

  function forecastUrl(lat, lon) {
    return "https://api.open-meteo.com/v1/forecast?latitude=" + lat + "&longitude=" + lon +
      "&current=temperature_2m,apparent_temperature,relative_humidity_2m,is_day,precipitation,weather_code,wind_speed_10m,wind_direction_10m,wind_gusts_10m" +
      "&hourly=temperature_2m,precipitation_probability,precipitation,weather_code,is_day,wind_gusts_10m" +
      "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,uv_index_max,sunrise,sunset,daylight_duration" +
      "&timezone=auto&forecast_days=7";
  }
  function airUrl(lat, lon) {
    return "https://air-quality-api.open-meteo.com/v1/air-quality?latitude=" + lat + "&longitude=" + lon +
      "&current=european_aqi,us_aqi,alder_pollen,birch_pollen,grass_pollen,mugwort_pollen,olive_pollen,ragweed_pollen&timezone=auto";
  }
  function searchUrl(q) { return "https://geocoding-api.open-meteo.com/v1/search?count=6&language=en&format=json&name=" + encodeURIComponent(q); }

  // units: metric, uk (°C and mph) or us
  function temp(c, u) { return c == null ? "–" : Math.round(u === "us" ? c * 9 / 5 + 32 : c) + 0 + "°"; }
  function wind(kmh, u) { return kmh == null ? "–" : u === "metric" ? Math.round(kmh) + " km/h" : Math.round(kmh / 1.609344) + " mph"; }
  function rain(mm, u) {
    if (mm == null) return "–";
    if (u === "us") { var i = mm / 25.4; return mm > 0 && i < 0.01 ? "<0.01 in" : (i ? i.toFixed(2) : "0") + " in"; }
    return (mm >= 10 ? Math.round(mm) : Math.round(mm * 10) / 10) + " mm";
  }
  function compass(deg) { return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.round(deg / 45) % 8]; }
  function level(v, steps) { for (var i = 0; i < steps.length; i++) if (v < steps[i][0]) return steps[i][1]; return steps[steps.length - 1][1]; }
  function uvWord(v) { return level(Math.round(v), [[3, "Low"], [6, "Moderate"], [8, "High"], [11, "Very high"], [Infinity, "Extreme"]]); }

  // times come as the place's own local time ("2026-12-22T15:00"), so they're read as text and never shifted
  function hourOf(t) { return +t.slice(11, 13); }
  function clock(t, h12) {
    var h = hourOf(t), m = t.slice(14, 16);
    return h12 ? (h % 12 || 12) + (m === "00" ? "" : ":" + m) + (h < 12 ? " am" : " pm") : t.slice(11, 16);
  }
  function dayName(date, long) {
    return new Date(date + "T12:00:00Z").toLocaleDateString("en-GB", {weekday: long ? "long" : "short", timeZone: "UTC"});
  }

  var WET = {drizzle: "Drizzle", rain: "Rain", sleet: "Freezing rain", snow: "Snow", storm: "Thunderstorms"};

  function model(f) {
    var c = f.current, H = f.hourly, D = f.daily, nowH = c.time.slice(0, 13) + ":00";
    var start = Math.max(0, H.time.indexOf(nowH));
    var hours = H.time.map(function (t, i) {
      // rain and gust figures cover the hour *before* their time, so the hour that starts now is the next entry
      var n = Math.min(i + 1, H.time.length - 1);
      return {time: t, temp: H.temperature_2m[i], prob: H.precipitation_probability[n], mm: H.precipitation[n], gust: H.wind_gusts_10m[n], code: H.weather_code[i], day: !!H.is_day[i]};
    });
    var days = D.time.map(function (d, i) {
      return {date: d, name: i ? dayName(d) : "Today", max: D.temperature_2m_max[i], min: D.temperature_2m_min[i], mm: D.precipitation_sum[i], prob: D.precipitation_probability_max[i],
        uv: D.uv_index_max[i], sunrise: D.sunrise[i], sunset: D.sunset[i], light: D.daylight_duration[i], code: dayCode(d, D.weather_code[i], D.precipitation_sum[i], D.precipitation_probability_max[i], hours)};
    });
    hours = hours.slice(start);
    return {now: {time: c.time, temp: c.temperature_2m, feels: c.apparent_temperature, humidity: c.relative_humidity_2m, day: !!c.is_day, mm: c.precipitation, code: c.weather_code,
      wind: c.wind_speed_10m, from: c.wind_direction_10m, gust: c.wind_gusts_10m}, hours: hours, days: days};
  }

  // a day's own code is its worst moment, so one drizzly hour at 4 am makes a sunny day look wet.
  // Unless rain is actually likely, show the most common daytime sky instead
  function dayCode(date, worst, mm, prob, hours) {
    if (worst < 50 || (mm >= 1 && !(prob < 40))) return worst;
    var n = {}, best = null;
    hours.forEach(function (h) {
      if (h.time.slice(0, 10) !== date || hourOf(h.time) < 8 || hourOf(h.time) > 20 || h.code == null || h.code >= 50) return;
      n[h.code] = (n[h.code] || 0) + 1;
      if (best === null || n[h.code] > n[best]) best = h.code;
    });
    return best === null ? worst : best;
  }

  function isWet(h) { return h.mm >= 0.1 && (h.prob == null || h.prob >= 50); }
  // the one line most people open a weather page for
  function headline(m, h12) {
    var next = m.hours.slice(0, 24), today = m.now.time.slice(0, 10);
    function word(h) { var k = code(h.code).icon; return WET[k] || "Rain"; }
    function when(h) {
      var d = h.time.slice(0, 10);
      return clock(h.time, h12) + (d === today ? "" : " tomorrow");
    }
    var nowWet = m.now.mm > 0 || WET[code(m.now.code).icon];
    if (nowWet) {
      var w = WET[code(m.now.code).icon] || "Rain", dry = next.slice(1).filter(function (h) { return !isWet(h); })[0];
      return dry ? w + " until about " + when(dry) : w + " for the next 24 hours";
    }
    var wet = next.filter(isWet)[0];
    if (wet) return wet === next[0] ? word(wet) + " likely within the hour" : word(wet) + " likely from about " + when(wet);
    var top = Math.max.apply(null, next.map(function (h) { return h.prob || 0; }));
    return top >= 25 ? "Probably dry for the next 24 hours (" + top + "% chance of rain at most)" : "Dry for the next 24 hours";
  }
  // things worth a heads-up, at most two
  function extras(m, u) {
    var a = m.days[0], b = m.days[1], out = [], gust = Math.max.apply(null, m.hours.slice(0, 12).map(function (h) { return h.gust || 0; }));
    if (gust >= 60) out.push("Gusts up to " + wind(gust, u) + " in the next 12 hours");
    if (a.uv >= 6 && m.now.day) out.push("Strong sun today, UV up to " + Math.round(a.uv));
    if (b) {
      var f = u === "us" ? 9 / 5 : 1, d = Math.round(b.max * f) - Math.round(a.max * f), big = u === "us" ? 5 : 3;
      out.push(Math.abs(d) >= big ? "Tomorrow is " + Math.abs(d) + "° " + (d > 0 ? "warmer" : "colder") : "Tomorrow is about the same temperature");
    }
    return out.slice(0, 2);
  }

  var POLLEN = {alder_pollen: "Alder", birch_pollen: "Birch", grass_pollen: "Grass", mugwort_pollen: "Mugwort", olive_pollen: "Olive", ragweed_pollen: "Ragweed"};
  // Europe's own index where the European model covers the place (that's also the only place with pollen), the US one elsewhere
  function air(a) {
    var c = a && a.current;
    if (!c) return null;
    var types = Object.keys(POLLEN).filter(function (k) { return c[k] != null; }), eu = types.length > 0 && c.european_aqi != null, v = eu ? c.european_aqi : c.us_aqi;
    if (v == null) return null;
    var top = types.sort(function (x, y) { return c[y] - c[x]; })[0];
    return {value: Math.round(v), scale: eu ? "European index" : "US index",
      word: eu ? level(v, [[20, "Good"], [40, "Fair"], [60, "Moderate"], [80, "Poor"], [100, "Very poor"], [Infinity, "Extremely poor"]])
        : level(v, [[51, "Good"], [101, "Moderate"], [151, "Unhealthy for sensitive groups"], [201, "Unhealthy"], [301, "Very unhealthy"], [Infinity, "Hazardous"]]),
      pollen: top && c[top] >= 1 ? POLLEN[top] + " pollen: " + Math.round(c[top]) + " grains/m³" : ""};
  }

  // shareable address: #51.51,-0.13,London
  function toHash(p) { return "#" + p.lat + "," + p.lon + "," + encodeURIComponent(p.name); }
  function fromHash(h) {
    var m = /^#(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)(?:,(.*))?$/.exec(h || ""), name = "";
    if (!m || Math.abs(m[1]) > 90 || Math.abs(m[2]) > 180) return null;
    try { name = decodeURIComponent(m[3] || ""); } catch (e) {}
    return {lat: +m[1], lon: +m[2], name: name.slice(0, 80) || m[1] + ", " + m[2], sub: ""};
  }
  function place(r) {
    return {lat: Math.round(r.latitude * 100) / 100, lon: Math.round(r.longitude * 100) / 100, name: r.name,
      sub: [r.admin1, r.country].filter(function (x, i, a) { return x && x !== r.name && a.indexOf(x) === i; }).join(", ")};
  }

  var api = {code: code, forecastUrl: forecastUrl, airUrl: airUrl, searchUrl: searchUrl, temp: temp, wind: wind, rain: rain, compass: compass, uvWord: uvWord,
    clock: clock, hourOf: hourOf, dayName: dayName, model: model, headline: headline, extras: extras, air: air, toHash: toHash, fromHash: fromHash, place: place};
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.Weather = api;
})(this);
