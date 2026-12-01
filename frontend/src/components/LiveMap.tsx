// src/components/LiveMap.tsx
// Officials' live map: the areas live disaster feeds say are affected right now (SACHET alerts,
// GDACS, USGS earthquakes, NASA FIRMS fires, Copernicus satellite flood maps), with each claim's
// photo location on top. Pin colour = damage; ring colour = inside / near / outside a live area.
// Data comes from GET /staff/dashboard/* (staff key) and the public /disasters/* routes.
import React, { useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { getDashboard, getFloodScenes, errorText } from '../api/client';
import i18n from '../i18n';

interface Props {
  onSelectClaim: (claimId: string) => void;
  refreshKey: number; // bump to reload (e.g. after the staff key is entered)
}

const FLAG_TEXT: Record<string, string> = {
  duplicate_photo: 'Same photo in another claim',
  gps_mismatch: 'Photo taken far from the phone',
  not_genuine_photo: 'May not be a real photo',
  possible_same_house: 'Another claim from the same house',
  phone_many_claims: 'One phone behind many claims',
  outside_flood_extent: 'Outside the satellite flood map',
  no_building_at_location: 'No building at this spot on the map',
  crop_no_vegetation_before: 'No crop seen there before',
  crop_unchanged_after: 'Crop looks unchanged by satellite',
  crop_satellite_mismatch: 'Crop loss not seen by satellite',
  outside_disaster_area: 'Outside the disaster area',
  no_location: 'No location',
};
const HAZARD_COLOUR: Record<string, string> = {
  flood: '#1F6FB2', tsunami: '#117A8B', cyclone: '#6C3483', earthquake: '#8E5B2A',
  fire: '#D35400', landslide: '#7D6608', drought: '#B7950B', hail: '#2E86C1',
};
const AREA_RING: Record<string, string> = { inside: '#1E8449', near: '#E3A72F', outside: '#C0392B' };
// Copernicus flood map pixels: 1 = water (blue), everything else transparent
const FLOOD_COLORMAP = encodeURIComponent(JSON.stringify({ '0': [0, 0, 0, 0], '1': [31, 111, 178, 230] }));

function areaStyle(p: any): L.PathOptions {
  const c = HAZARD_COLOUR[(p.hazards || [])[0]] || '#555';
  if (p.kind === 'observed') return { color: c, weight: 1, fillColor: c, fillOpacity: 0.35 };
  if (p.kind === 'estimated') return { color: c, weight: 1.5, dashArray: '2 6', fillColor: c, fillOpacity: 0.08 };
  return { color: c, weight: 2, dashArray: '6 4', fillColor: c, fillOpacity: 0.2 }; // official warning area
}

function areaPopup(p: any): string {
  const esc = (x: any) => String(x ?? '').replace(/[&<>"]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch]!));
  const when = (x?: string) => (x ? new Date(x).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) : '');
  const kind = { warning: 'official alert area', observed: 'observed by satellite', estimated: 'estimated from the event' }[p.kind as string] || '';
  return `<strong>${esc(p.title)}</strong><br/>${esc(p.source)} · ${esc(kind)}<br/>${when(p.start)}${p.end ? ' → ' + when(p.end) : ''}` +
    (p.detail ? `<br/>${esc(p.detail)}` : '') +
    (p.url && /^https?:/.test(p.url) ? `<br/><a href="${esc(p.url)}" target="_blank" rel="noreferrer">Source</a>` : '');
}

function colour(score: number): string {
  if (score >= 70) return '#C0392B';
  if (score >= 40) return '#E3A72F';
  return '#3E6B48';
}

export const LiveMap: React.FC<Props> = ({ onSelectClaim, refreshKey }) => {
  const box = useRef<HTMLDivElement | null>(null);
  const map = useRef<L.Map | null>(null);
  const layers = useRef<L.LayerGroup | null>(null);
  const areaLayer = useRef<L.LayerGroup | null>(null);
  const satLayer = useRef<L.LayerGroup | null>(null);
  const [areasInfo, setAreasInfo] = useState<{ count: number; updated?: string; bySource: Record<string, number> } | null>(null);
  const [summary, setSummary] = useState<any>(null);
  const [flags, setFlags] = useState<any[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [noLocation, setNoLocation] = useState<number>(0);
  // The parent's handler changes every render; keep the latest without reloading the map.
  const select = useRef(onSelectClaim);
  select.current = onSelectClaim;

  useEffect(() => {
    if (!box.current || map.current) return;
    map.current = L.map(box.current, { zoomControl: true }).setView([22.5, 82.5], 5);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18,
      attribution: '© OpenStreetMap · Alerts: NDMA SACHET, GDACS, USGS, NASA FIRMS · Flood maps: Copernicus EMS GFM',
    }).addTo(map.current);
    satLayer.current = L.layerGroup().addTo(map.current);
    areaLayer.current = L.layerGroup().addTo(map.current);
    layers.current = L.layerGroup().addTo(map.current);
    L.control
      .layers(undefined, {
        [i18n.t('official.layerAlerts', 'Live disaster areas')]: areaLayer.current,
        [i18n.t('official.layerSatellite', 'Satellite flood maps')]: satLayer.current,
        [i18n.t('official.layerClaims', 'Claims')]: layers.current,
      }, { collapsed: true })
      .addTo(map.current);
    return () => {
      map.current?.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setError(null);
        const [claims, areas, sum, fraud] = await Promise.all([
          getDashboard('claims.geojson'),
          getDashboard('disaster-areas.geojson').catch(() => null),
          getDashboard('summary'),
          getDashboard('fraud-flags').catch(() => ({ items: [] })),
        ]);
        if (cancelled || !map.current || !layers.current || !areaLayer.current) return;
        layers.current.clearLayers();
        areaLayer.current.clearLayers();
        let areaBounds: L.LatLngBounds | null = null;
        const bySource: Record<string, number> = {};
        if (areas?.features?.length) {
          const g = L.geoJSON(areas, {
            style: (f) => areaStyle(f?.properties || {}),
            onEachFeature: (f, layer) => layer.bindPopup(areaPopup(f.properties || {})),
          }).addTo(areaLayer.current);
          areaBounds = g.getBounds();
          for (const f of areas.features) bySource[f.properties.source] = (bySource[f.properties.source] || 0) + 1;
        }
        setAreasInfo({ count: areas?.features?.length || 0, updated: areas?.updated_at, bySource });

        // Copernicus satellite flood maps that found water in the last week (drawn as image tiles)
        getFloodScenes().then(async (scenes) => {
          if (cancelled || !satLayer.current) return;
          satLayer.current.clearLayers();
          for (const sc of scenes.slice(0, 8)) {
            if (!sc.tilejson) continue;
            try {
              const tj = await (await fetch(`${sc.tilejson}&colormap=${FLOOD_COLORMAP}`)).json();
              if (tj?.tiles?.[0] && satLayer.current) {
                L.tileLayer(tj.tiles[0], { opacity: 0.85, maxNativeZoom: 14, bounds: tj.bounds ? L.latLngBounds([tj.bounds[1], tj.bounds[0]], [tj.bounds[3], tj.bounds[2]]) : undefined })
                  .addTo(satLayer.current);
              }
            } catch {
              /* the tile service is optional: the photo checks read the same maps on the server */
            }
          }
        });

        const points: L.LatLng[] = [];
        for (const f of claims.features || []) {
          const [lon, lat] = f.geometry.coordinates;
          const p = f.properties;
          const ll = L.latLng(lat, lon);
          points.push(ll);
          const flagText = (p.flags || []).map((x: string) => FLAG_TEXT[x] || x).join(', ');
          // No GPS in the photos: the dot sits at the state's centre, drawn hollow and dashed.
          const approx = p.location === 'approximate_state';
          const ring = AREA_RING[p.area_status as string];
          L.circleMarker(ll, {
            radius: approx ? 11 : 9,
            color: approx ? colour(p.damage_score) : ring || '#FFFFFF',
            weight: ring && !approx ? 3.5 : 2,
            dashArray: approx ? '4 3' : undefined,
            fillColor: colour(p.damage_score),
            fillOpacity: approx ? 0.25 : 0.95,
          })
            .bindTooltip(
              `${p.claim_id}${p.village ? ` · ${p.village}` : ''} · damage ${p.damage_score}` +
                (approx
                  ? ` · ${i18n.t('official.approxLocation', 'approximate: no GPS in photos, shown at state centre')}`
                  : ` · ${i18n.t('official.exactLocation', 'exact GPS')}`) +
                (p.satellite_damage_grade ? ` · satellite: ${p.satellite_damage_grade}` : '') +
                (p.area_status
                  ? ` · ${{ inside: 'inside live disaster area', near: 'near a live disaster area', outside: 'outside live disaster areas', pending: 'waiting for live map', no_live_data: 'no live map for this event' }[p.area_status as string] || p.area_status}` +
                    (p.area_match ? ` (${p.area_match})` : '')
                  : '') +
                (flagText ? ` · ⚠ ${flagText}` : '')
            )
            .on('click', () => select.current(p.claim_id))
            .addTo(layers.current);
        }
        if (points.length) map.current.fitBounds(L.latLngBounds(points).pad(0.4), { maxZoom: 15 });
        else if (areaBounds && areaBounds.isValid()) map.current.fitBounds(areaBounds.pad(0.1), { maxZoom: 9 });
        setNoLocation(claims.no_location_count || 0);
        setSummary(sum);
        setFlags(fraud.items || []);
      } catch (e) {
        if (!cancelled) setError(errorText(e));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [refreshKey]);

  return (
    <div>
      <div
        ref={box}
        style={{ width: '100%', height: '320px', borderRadius: '14px', border: '1.5px solid var(--border)', zIndex: 0 }}
        aria-label="Map of claims and the satellite flood extent"
      />
      {error && (
        <p role="alert" style={{ color: '#8A1C1C', fontWeight: 700, margin: '8px 0 0 0' }}>
          {error}
        </p>
      )}
      <p style={{ margin: '8px 0 0 0', fontSize: '0.82rem', color: 'var(--text-muted)', fontWeight: 600 }}>
        {i18n.t('official.gpsLegend', 'Solid dot = exact GPS from the photo. Hollow dashed dot = approximate (state centre).')}
        {noLocation > 0 &&
          ` ${i18n.t('official.noLocationCount', { count: noLocation, defaultValue: `${noLocation} claim(s) have no location and are not on the map.` })}`}
      </p>
      {summary && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', marginTop: '10px', fontSize: '0.85rem', fontWeight: 700 }}>
          <span className="badge">📸 {summary.photos} photos · {summary.claims} claims</span>
          <span className="badge">🔴 {summary.by_severity?.severe ?? 0} severe</span>
          <span className="badge">🛰️ {summary.claims_inside_area ?? 0} inside a live disaster area</span>
          <span className="badge">⚠ {summary.claims_flagged} flagged</span>
        </div>
      )}
      {flags.length > 0 && (
        <div style={{ marginTop: '10px' }}>
          <strong style={{ fontSize: '0.95rem' }}>{i18n.t('official.needsHumanCheck', 'Needs a human check')}</strong>
          <ul style={{ margin: '6px 0 0 0', paddingLeft: '18px', fontSize: '0.88rem' }}>
            {flags.slice(0, 6).map((f, i) => (
              <li key={i}>
                <button
                  onClick={() => select.current(f.claim_id)}
                  style={{ background: 'none', border: 'none', padding: 0, color: 'var(--primary)', fontWeight: 700, cursor: 'pointer' }}
                >
                  {f.claim_id}
                </button>
                : {FLAG_TEXT[f.type] || f.type}
                {f.other_claim_id ? ` (${f.other_claim_id})` : ''} · {f.action}
              </li>
            ))}
          </ul>
        </div>
      )}
      <p style={{ margin: '8px 0 0 0', fontSize: '0.78rem', color: 'var(--text-muted)' }}>
        {i18n.t('official.mapLegendLive', 'Dot colour = damage (🔴 ≥ 70 · 🟡 40–69 · 🟢 below 40). Ring = live area check (green inside · amber near · red outside). Shaded shapes = live disaster areas: dashed = official alert, solid = seen by satellite, dotted = estimated. Click a shape for its source, a dot to open the claim.')}
      </p>
      {areasInfo && (
        <p style={{ margin: '4px 0 0 0', fontSize: '0.78rem', color: 'var(--text-muted)' }}>
          {areasInfo.count > 0
            ? i18n.t('official.liveAreasCount', {
                count: areasInfo.count,
                sources: Object.entries(areasInfo.bySource).map(([k, v]) => `${k} ${v}`).join(' · '),
                when: areasInfo.updated ? new Date(areasInfo.updated).toLocaleString('en-IN', { hour12: false }) : '—',
                defaultValue: `${areasInfo.count} live disaster areas (last 14 days): ${Object.entries(areasInfo.bySource).map(([k, v]) => `${k} ${v}`).join(' · ')}. Feeds read ${areasInfo.updated ? new Date(areasInfo.updated).toLocaleString('en-IN', { hour12: false }) : '—'}.`,
              })
            : i18n.t('official.noLiveAreas', 'No live disaster areas in India in the last 14 days (feeds are read every 30 minutes).')}
        </p>
      )}
    </div>
  );
};
