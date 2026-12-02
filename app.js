let map, markerLayer, rawData=[];
const $=id=>document.getElementById(id);
const esc=v=>String(v??'—').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(v,d=2)=>v==null||v===''||!Number.isFinite(Number(v))?'—':Number(v).toLocaleString('id-ID',{maximumFractionDigits:d});
const rp=v=>v==null?'—':'Rp '+num(v,0);
const label=r=>r?`${r.ID_SPKLU} - ${r['Nama Stasiun']}`:'—';
const find=id=>rawData.find(r=>String(r.ID_SPKLU)===String(id));
const color=r=>r.PERAN_RELOKASI==='UNIT PENGGANTI'?'#8055a5':({'OPTIMAL':'#198754','TAMBAH UNIT':'#e5a000','POTENSI RELOKASI':'#dc3545'}[r.REKOMENDASI]||'#64748b');
const coord=r=>r&&r.Latitude!=null&&r.Longitude!=null&&Number.isFinite(+r.Latitude)&&Number.isFinite(+r.Longitude)&&Math.abs(+r.Latitude)<=90&&Math.abs(+r.Longitude)<=180&&!(+r.Latitude===0&&+r.Longitude===0)?[+r.Latitude,+r.Longitude]:null;
function fill(id,values){const s=$(id);s.replaceChildren(new Option('Semua','ALL'));values.forEach(v=>s.add(new Option(v,v)));}
function details(r)
{
    const donor=find(r.ID_DONOR),target=find(r.ID_PENERIMA),rep=find(r.ID_PENGGANTI);return `<strong>
    ${esc(r.REKOMENDASI)}</strong><br><small>${esc(r.PERAN_RELOKASI||'—')} · Awal: ${esc(r.KATEGORI_AWAL)}</small>
    <br>${donor?'Donor: '+esc(label(donor))+' · '+num(r.JARAK_DONOR_KM)+' km<br>':''}${target?'Tujuan fisik: '+esc(label(target))+'<br>':''}${rep?'Pengganti fisik: '+esc(label(rep))+' · '+num(r.KAPASITAS_PENGGANTI)+' kW<br>':''}
    ${r.METODE_PENGGANTI==='PENGADAAN BARU'?'Pengganti: pengadaan baru<br>':''}
    <small>${esc(r.STATUS_RELOKASI)} ${esc(r.CATATAN_LOKASI_ASAL==='-'?'':r.CATATAN_LOKASI_ASAL)} ${esc(r.ALASAN_MATCHING==='-'?'':r.ALASAN_MATCHING)}</small>`;
}
function applyFilters(){const rows=rawData.filter(r=>[['filterUP3','UP3'],['filterType','TYPE CHARGE'],['filterKapasitas','KAPASITAS'],['filterStatus','REKOMENDASI'],['filterRole','PERAN_RELOKASI']].every(([id,k])=>$(id).value==='ALL'||String(r[k])===$(id).value));render(rows);}
function render(rows)
{
    markerLayer.clearLayers();
    $('tableBody').innerHTML='';
    const receivers=rows.filter(r=>r.REKOMENDASI==='TAMBAH UNIT');
    $('summary').innerHTML=[['SPKLU',rows.length],['Tambah unit',receivers.length],['Usulan relokasi',receivers.filter(r=>r.METODE_TAMBAH_UNIT==='RELOKASI').length],['Pengadaan baru',receivers.filter(r=>r.METODE_TAMBAH_UNIT==='PENGADAAN BARU').length],['Potensi hemat',rp(receivers.reduce((s,r)=>s+(Number(r.PENGHEMATAN)||0),0))]].map(([k,v])=>`<div class="col">
    <div class="card p-3 h-100">
    <small>${k}</small>
    <strong class="fs-5">${v}</strong></div></div>`).join('');
for(const r of rows)
{
    const tr=document.createElement('tr');
    tr.innerHTML=`<td><b>${esc(label(r))}
    </b><br><small>${esc(r.UP3)} / ${esc(r.ULP)} · ${esc(r['TYPE CHARGE'])}</small></td>
    <td>${num(r.RATA2TRANSAKSI)}</td>
    <td>${num(r.RATA2KWH)}</td><td>${num(r.UTILISASI_ENERGI_PERSEN)}%</td>
    <td>${num(r.KAPASITAS)} → ${num(r.KAPASITAS_PASCA)}<br><small>Min. pengganti: ${num(r.MIN_KAPASITAS_PENGGANTI)} kW</small></td><td>${num(r.SCORE,4)}</td>
    <td><span class="dot" style="background:${color(r)}"></span>${details(r)}</td>
    <td>${esc(r.METODE_TAMBAH_UNIT)}<br>Baru: ${rp(r.BIAYA)}<br>Relokasi: ${rp(r.ESTIMASI_BIAYA_RELOKASI)}<br>Hemat: ${rp(r.PENGHEMATAN)}</td>`;$('tableBody').append(tr);const c=coord(r);if(c)
    {
        L.circleMarker(c,{radius:8,color:'#fff',weight:2,fillColor:color(r),fillOpacity:.95}).bindPopup(`<b>${esc(label(r))}</b><br>${details(r)}
    <br>Energi: ${num(r.RATA2KWH)} kWh/bulan`).addTo(markerLayer);const target=find(r.ID_PENERIMA);
     if(coord(target)&&$('showRoutes').checked)L.polyline([c,coord(target)],{color:color(r),dashArray:'6 5',weight:2}).bindTooltip(esc(label(r)+' → '+label(target))).addTo(markerLayer);
    }
}
if(!rows.length)$('tableBody').innerHTML='<tr><td colspan="8">Tidak ada data sesuai filter.</td></tr>';
}
async function init()
{
    map=L.map('map').setView([-0.02633,109.342504],7);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'© OpenStreetMap contributors'}).addTo(map);markerLayer=L.layerGroup().addTo(map);
    try{
        const [a,b]=await Promise.all(['ahp_results.json','data_spklu.json'].map(async u=>
        {
            const r=await fetch(u,{cache:'no-store'});
             if(!r.ok)throw Error(u+' HTTP '+r.status);
            return r.json();}));if(a.error)throw Error(a.error);
        if(!Array.isArray(b))throw Error('Format data tidak valid');
        rawData=b;
        $('ahpWeightBody').innerHTML='<tr>'+['Transaksi','Pengguna EV','Kapasitas','Biaya','Umur'].map(k=>`<td>${num(a.weights[k]*100,4)}%</td>`).join('')+'</tr>';
        $('ahpFooter').textContent=`CR: ${a.cr} · ${a.is_consistent?'Konsisten':'Tidak konsisten'}`;
        for(const [id,k] of [['filterUP3','UP3'],['filterType','TYPE CHARGE'],['filterKapasitas','KAPASITAS'],['filterStatus','REKOMENDASI'],['filterRole','PERAN_RELOKASI']])
            fill(id,[...new Set(b.map(r=>r[k]).filter(v=>v!=null&&v!==''))].sort());applyFilters();$('message').textContent=b.length?'':'Data kosong';
             }catch(e){$('message').textContent='Gagal memuat: '+e.message;}}
document.addEventListener('DOMContentLoaded',init);
