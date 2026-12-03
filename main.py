import pandas as pd
import numpy as np
import json
import requests
from io import StringIO

URL_DATA = 'https://docs.google.com/spreadsheets/d/e/2PACX-1vQpro3esJDAdEsGRc-UbAtwqsUony4zn4jb6xtuAfAdEaJjtGLCkZMa75qMzi5-pnUdv3uiGfusHr_t/pub?gid=312487335&single=true&output=csv'
URL_MATRIKS = 'https://docs.google.com/spreadsheets/d/e/2PACX-1vQpro3esJDAdEsGRc-UbAtwqsUony4zn4jb6xtuAfAdEaJjtGLCkZMa75qMzi5-pnUdv3uiGfusHr_t/pub?gid=1780305250&single=true&output=csv'

# ================= FETCH DATA =================
def fetch_csv(url):
    res = requests.get(url, timeout=30)
    if res.status_code != 200 or "html" in res.text.lower():
        raise Exception("Gagal ambil CSV")
    return pd.read_csv(StringIO(res.text), dtype=str)

# Ambang relatif sementara; kalibrasi dengan data utilisasi aktual.
Q_HIGH = 0.8
Q_LOW = 0.2


RADIUS_KM = 25.0
TOLERANSI_KAPASITAS = 0.20
HARI = 30
JAM = 24
UTIL_TARGET = 0.30
GROWTH = 1.20
MIN_KW = 7.0
MIN_PROPORSI_OPTIMAL = 0.50
MIN_UMUR_RELOKASI = 1.0  # wajib lebih dari satu tahun
RADIUS_PENGGANTI_KM = 25.0  # Asumsi awal, dapat disesuaikan


def jarak_km(a, b):
    x = np.array([a['LATITUDE'], a['LONGITUDE'], b['LATITUDE'], b['LONGITUDE']], dtype=float)
    if not np.isfinite(x).all() or abs(x[0]) > 90 or abs(x[2]) > 90 or abs(x[1]) > 180 or abs(x[3]) > 180:
        return np.nan
    if (x[0] == x[1] == 0) or (x[2] == x[3] == 0):
        return np.nan
    lat1, lon1, lat2, lon2 = np.radians(x)
    h = np.sin((lat2-lat1)/2)**2 + np.cos(lat1)*np.cos(lat2)*np.sin((lon2-lon1)/2)**2
    return float(12742*np.arcsin(np.sqrt(np.clip(h, 0, 1))))


def angka(v):
    return pd.to_numeric(str(v).strip().replace(',', '.'), errors='coerce')


def buat_rekomendasi(df, valid):
    df = df.copy()
    tx = 'RATA2TRANSAKSI'
    aktif = df.loc[valid & df[tx].gt(0)]
    qh, ql = aktif['SCORE'].quantile([Q_HIGH, Q_LOW])
    th, tl = aktif[tx].quantile([Q_HIGH, Q_LOW])
    df['REKOMENDASI'] = 'PERLU VALIDASI DATA'
    df.loc[valid, 'REKOMENDASI'] = 'OPTIMAL'
    zero = valid & df[tx].eq(0)
    low = valid & df[tx].gt(0) & df[tx].le(tl) & df['SCORE'].le(ql)
    high = valid & df[tx].ge(th) & df[tx].gt(0) & df['SCORE'].ge(qh)
    # Tidak memaksakan kategori ekstrem jika distribusi tidak membedakan lokasi.
    if not aktif.empty and th > tl and qh > ql:
        df.loc[low, 'REKOMENDASI'] = 'POTENSI RELOKASI'
        df.loc[high, 'REKOMENDASI'] = 'TAMBAH UNIT'
    df.loc[zero, 'REKOMENDASI'] = 'POTENSI RELOKASI'
    df['REKOMENDASI_DETAIL'] = df['REKOMENDASI']
    df.loc[zero, 'REKOMENDASI_DETAIL'] = 'POTENSI RELOKASI (Transaksi 0; verifikasi operasional)'
    umur = pd.to_numeric(df['UMUR'], errors='coerce')
    umur_valid = np.isfinite(umur) & umur.ge(0)
    df['LAYAK_UMUR_RELOKASI'] = umur_valid & umur.gt(MIN_UMUR_RELOKASI)
    df['STATUS_UMUR'] = np.select([~umur_valid, umur.le(MIN_UMUR_RELOKASI)], ['PERLU VALIDASI UMUR', 'PROTEKSI SPKLU BARU'], default='MEMENUHI SYARAT UMUR')
    protected = valid & umur_valid & umur.le(MIN_UMUR_RELOKASI) & df['REKOMENDASI'].eq('POTENSI RELOKASI')
    df.loc[protected, 'REKOMENDASI'] = 'OPTIMALISASI — SPKLU BARU'
    df.loc[protected, 'REKOMENDASI_DETAIL'] = 'OPTIMALISASI — SPKLU BARU (umur <= 1 tahun; tidak boleh dipindahkan)'
    df['PENGGANTI_LOKASI'] = '-' 
    df['STATUS_RELOKASI'] = '-'
    # BIAYA_RELOKASI adalah biaya per unit yang dipindahkan.
    # BIAYA pada penerima adalah biaya pengadaan baru; jarak bukan komponen biaya.
    for c in ['LATITUDE', 'LONGITUDE', 'BIAYA_RELOKASI']:
        df[c] = df[c].map(angka) if c in df else np.nan
    # Alias output untuk kompatibilitas dashboard, bukan kolom input wajib.
    df['BIAYA_PENGADAAN_BARU'] = df['BIAYA'].map(angka)
    for c in ['ID_DONOR', 'UP3_DONOR', 'ID_PENGGANTI', 'METODE_TAMBAH_UNIT', 'ALASAN_MATCHING']:
        df[c] = '-'
    for c in ['JARAK_DONOR_KM', 'KAPASITAS_DONOR', 'SELISIH_KAPASITAS_PERSEN', 'PRIORITAS_MATCHING', 'BIAYA_RELOKASI_DONOR', 'BIAYA_RELOKASI_PENGGANTI', 'ESTIMASI_BIAYA_RELOKASI', 'PENGHEMATAN', 'JARAK_PENGGANTI_KM', 'KAPASITAS_SETELAH_RELOKASI']:
        df[c] = np.nan
    df['KATEGORI_AWAL'] = df['REKOMENDASI']
    df['RATA2KWH'] = df['RATA2KWH'].map(angka) if 'RATA2KWH' in df else np.nan
    energy = df['RATA2KWH'].where(df['RATA2KWH'].ge(0) & np.isfinite(df['RATA2KWH']))
    df['UTILISASI_ENERGI_PERSEN'] = energy / df['KAPASITAS'].where(df['KAPASITAS'].gt(0)) / (HARI * JAM) * 100
    df['MIN_KAPASITAS_PENGGANTI'] = (energy * GROWTH / (HARI * JAM * UTIL_TARGET)).clip(lower=MIN_KW)
    optimal_mask = df['KATEGORI_AWAL'].eq('OPTIMAL')
    df.loc[optimal_mask, 'MIN_KAPASITAS_PENGGANTI'] = np.maximum(df.loc[optimal_mask, 'MIN_KAPASITAS_PENGGANTI'], df.loc[optimal_mask, 'KAPASITAS'] * MIN_PROPORSI_OPTIMAL)
    df['PERAN_RELOKASI'] = '-'
    df['KAPASITAS_PASCA'] = df['KAPASITAS']
    df['CATATAN_ENERGI'] = np.where(energy.isna(), 'RATA2KWH belum valid', 'Estimasi energi bulanan; verifikasi beban puncak')
    for c in ['ID_PENERIMA', 'ID_DONOR_UTAMA', 'METODE_PENGGANTI', 'CATATAN_LOKASI_ASAL']:
        df[c] = '-'
    df['KAPASITAS_PENGGANTI'] = np.nan
    donors = df[valid & df['LAYAK_UMUR_RELOKASI'] & df['KATEGORI_AWAL'].isin(['POTENSI RELOKASI', 'OPTIMAL'])].copy()
    df.loc[df['KATEGORI_AWAL'].eq('POTENSI RELOKASI'), 'STATUS_RELOKASI'] = 'BELUM DIPASANGKAN'
    receivers = df[df['KATEGORI_AWAL'].eq('TAMBAH UNIT')].sort_values([tx, 'SCORE'], ascending=False)
    used = set()

    def geo(a, b):
        d = jarak_km(a, b)
        return (1 if np.isfinite(d) and d <= RADIUS_KM else (2 if a['UP3'] == b['UP3'] else 3), d)

    def label(r):
        return f"{r['ID_SPKLU']} - {r['Nama Stasiun']}"

    for i, rec in receivers.iterrows():
        candidates = []
        unknown = False
        unknown_energy = False
        new = rec['BIAYA']
        for j, donor in donors.iterrows():
            if j in used or donor['Nama Stasiun'] == rec['Nama Stasiun']:
                continue
            ratio = donor['KAPASITAS']/rec['KAPASITAS']
            if not 0.8-1e-9 <= ratio <= 1.2+1e-9:
                continue
            minimum = donor['MIN_KAPASITAS_PENGGANTI']
            if not np.isfinite(minimum):
                unknown_energy = True
                continue
            if minimum >= donor['KAPASITAS']:
                continue
            priority, distance = geo(donor, rec)
            cost = donor['BIAYA_RELOKASI']
            pool = donors[(donors['KATEGORI_AWAL'] == 'POTENSI RELOKASI') & ~donors.index.isin(used | {j}) & donors['KAPASITAS'].lt(donor['KAPASITAS']) & donors['KAPASITAS'].ge(minimum) & donors['Nama Stasiun'].ne(donor['Nama Stasiun']) & donors['Nama Stasiun'].ne(rec['Nama Stasiun'])]
            replacements = []
            for k, r in pool.iterrows():
                pr, dist = geo(r, donor)
                replacements.append(((pr, dist if np.isfinite(dist) else float('inf'), r[tx], -r['KAPASITAS'], str(r['ID_SPKLU'])), k, dist))
            optimal = donor['KATEGORI_AWAL'] == 'OPTIMAL'
            if not np.isfinite([cost, new]).all() or cost <= 0 or new <= 0:
                unknown = True
                continue
            if cost >= new:
                continue
            feasible = []
            for option in replacements:
                extra = donors.loc[option[1], 'BIAYA_RELOKASI']
                if not np.isfinite(extra) or extra <= 0:
                    unknown = True
                    continue
                if cost + extra < new:
                    feasible.append(option)
            replacement = min(feasible, key=lambda x:x[0]) if feasible else None
            if replacement is None:
                if optimal or replacements:
                    continue
                # Harga unit baru pengganti yang lebih kecil belum tersedia.
                # Jangan menganggap biaya pengadaan pengganti nol.
                unknown = True
                continue
            cost += donors.loc[replacement[1], 'BIAYA_RELOKASI']
            key = (optimal, priority, distance if np.isfinite(distance) else float('inf'), ratio < 1, abs(ratio-1), cost, donor[tx], donor['SCORE'], str(donor['ID_SPKLU']))
            candidates.append((key, j, replacement, distance, priority, cost))
        if not candidates:
            method = 'PERLU VALIDASI BIAYA' if unknown or not np.isfinite(new) or new <= 0 else ('PERLU VALIDASI ENERGI' if unknown_energy else 'PENGADAAN BARU')
            reason = 'Biaya belum lengkap' if method == 'PERLU VALIDASI BIAYA' else ('RATA2KWH donor belum valid' if method == 'PERLU VALIDASI ENERGI' else 'Tidak ada donor sesuai, ekonomis dan memenuhi syarat pengganti')
            df.loc[i, ['METODE_TAMBAH_UNIT', 'ALASAN_MATCHING', 'REKOMENDASI_DETAIL']] = [method, reason, f'TAMBAH UNIT ({method}: {reason})']
            if method == 'PENGADAAN BARU':
                df.loc[i, 'KAPASITAS_PASCA'] = 2 * rec['KAPASITAS']
                df.loc[i, 'PERAN_RELOKASI'] = 'PENERIMA PENGADAAN'
            continue
        _, j, replacement, distance, priority, cost = min(candidates, key=lambda x:x[0])
        donor = donors.loc[j]
        used.add(j)
        df.loc[i, 'BIAYA_RELOKASI_DONOR'] = donor['BIAYA_RELOKASI']
        df.loc[i, 'BIAYA_RELOKASI_PENGGANTI'] = donors.loc[replacement[1], 'BIAYA_RELOKASI']
        df.loc[i, 'PERAN_RELOKASI'] = 'PENERIMA'
        df.loc[j, 'PERAN_RELOKASI'] = 'DONOR UTAMA'
        df.loc[i, 'KAPASITAS_PASCA'] = rec['KAPASITAS'] + donor['KAPASITAS']
        df.loc[i, ['ID_DONOR', 'UP3_DONOR', 'METODE_TAMBAH_UNIT', 'ALASAN_MATCHING']] = [str(donor['ID_SPKLU']), donor['UP3'], 'RELOKASI', 'Usulan; verifikasi biaya total sesuai skenario, teknis dan cakupan seluruh lokasi']
        df.loc[i, ['JARAK_DONOR_KM', 'KAPASITAS_DONOR', 'SELISIH_KAPASITAS_PERSEN', 'PRIORITAS_MATCHING', 'ESTIMASI_BIAYA_RELOKASI', 'PENGHEMATAN', 'KAPASITAS_SETELAH_RELOKASI']] = [distance, donor['KAPASITAS'], (donor['KAPASITAS']/rec['KAPASITAS']-1)*100, priority, cost, new-cost, rec['KAPASITAS']+donor['KAPASITAS']]
        df.loc[i, 'REKOMENDASI_DETAIL'] = f"TAMBAH UNIT (Usulan dari: {label(donor)})"
        df.loc[j, 'REKOMENDASI'] = 'POTENSI RELOKASI'
        df.loc[j, 'REKOMENDASI_DETAIL'] = f"POTENSI RELOKASI (Asal kategori {donor['KATEGORI_AWAL']}; usulan ke: {label(rec)})"
        df.loc[j, 'ID_PENERIMA'] = str(rec['ID_SPKLU'])
        df.loc[j, 'STATUS_RELOKASI'] = 'USULAN - VERIFIKASI TEKNIS, BIAYA DAN CAKUPAN'
        if replacement is None:
            df.loc[j, 'METODE_PENGGANTI'] = 'PENGADAAN BARU'
            df.loc[j, 'PENGGANTI_LOKASI'] = f'Pengadaan unit baru di lokasi donor; minimum {donor["MIN_KAPASITAS_PENGGANTI"]:.2f} kW, di bawah {donor["KAPASITAS"]:g} kW'
            df.loc[j, 'KAPASITAS_PASCA'] = np.nan
        else:
            _, k, dist = replacement
            r = donors.loc[k]
            used.add(k)
            df.loc[k, 'PERAN_RELOKASI'] = 'UNIT PENGGANTI'
            df.loc[k, 'KAPASITAS_PASCA'] = 0
            df.loc[j, 'KAPASITAS_PASCA'] = r['KAPASITAS']
            df.loc[j, 'METODE_PENGGANTI'] = 'RELOKASI UNIT EKSISTING'
            df.loc[j, 'ID_PENGGANTI'] = str(r['ID_SPKLU'])
            df.loc[j, 'JARAK_PENGGANTI_KM'] = dist
            df.loc[j, 'KAPASITAS_PENGGANTI'] = r['KAPASITAS']
            df.loc[j, 'PENGGANTI_LOKASI'] = f"Unit fisik dari {label(r)} ({r['KAPASITAS']} kW) ke lokasi donor"
            df.loc[k, 'REKOMENDASI_DETAIL'] = f"POTENSI RELOKASI (Unit pengganti ke: {label(donor)})"
            df.loc[k, 'ID_PENERIMA'] = str(donor['ID_SPKLU'])
            df.loc[k, 'ID_DONOR_UTAMA'] = str(donor['ID_SPKLU'])
            df.loc[k, 'STATUS_RELOKASI'] = 'USULAN PENGGANTI - VALIDASI CAKUPAN ASAL'
            df.loc[k, 'CATATAN_LOKASI_ASAL'] = 'Lokasi asal unit pengganti berpotensi kosong; wajib kajian cakupan dan biaya tambahan sebelum persetujuan'
            df.loc[k, 'PENGGANTI_LOKASI'] = 'Belum ditentukan; kajian cakupan lokasi asal unit pengganti'
        df.loc[i, 'METODE_PENGGANTI'] = df.loc[j, 'METODE_PENGGANTI']
        df.loc[i, 'ID_PENGGANTI'] = df.loc[j, 'ID_PENGGANTI']
        df.loc[i, 'KAPASITAS_PENGGANTI'] = df.loc[j, 'KAPASITAS_PENGGANTI']
        df.loc[i, 'STATUS_RELOKASI'] = 'USULAN - BELUM DISETUJUI'
    return df


# ================= MAIN =================
def main():
    try:
        print("START")

        # ================= AHP: Hitung Bobot =================
        df_m = fetch_csv(URL_MATRIKS)
        df_m = df_m.set_index(df_m.columns[0]).astype(str)
        for col in df_m.columns:
            df_m[col] = df_m[col].str.replace(',', '.')
        df_m = df_m.apply(pd.to_numeric, errors='coerce')
        matrix = df_m.values
        if matrix.shape != (5, 5) or not np.isfinite(matrix).all() or (matrix <= 0).any():
            raise ValueError("Matriks AHP harus 5x5 dengan nilai positif dan lengkap")
        weights = (matrix / matrix.sum(axis=0)).mean(axis=1)
        n = len(matrix)
        lambda_max = np.mean(np.dot(matrix, weights) / weights)
        ci = (lambda_max - n) / (n - 1)
        cr = ci / 1.12
        if cr >= 0.1:
            raise Exception("Nilai Consistency Ratio tidak konsisten (≥ 0,1)")

        # ================= BACA DATA SPKLU =================
        df = fetch_csv(URL_DATA)
        df.columns = df.columns.str.strip()
        # Pertahankan nama asli untuk dashboard, buat alias internal.
        for source, target in [('Latitude', 'LATITUDE'), ('Longitude', 'LONGITUDE'), ('BIAYARELOKASI', 'BIAYA_RELOKASI')]:
            matches = [c for c in df.columns if c.casefold() == source.casefold()]
            if not matches:
                raise ValueError(f"Kolom spreadsheet tidak ditemukan: {source}")
            df[target] = df[matches[0]]
        mapping = {
            'RATA2TRANSAKSI': 'Transaksi',
            'KBLBB': 'Pengguna EV',
            'KAPASITAS': 'Kapasitas',
            'BIAYA': 'Biaya',
            'UMUR': 'Umur'
        }
        keys = list(mapping.keys())
        for col in keys:
            df[col] = pd.to_numeric(
                df[col].astype(str).str.replace(',', '.'),
                errors='coerce'
            )
        valid = (df[keys].notna().all(axis=1) & np.isfinite(df[keys]).all(axis=1)
                 & df[keys].ge(0).all(axis=1) & df['KAPASITAS'].gt(0)
                 & df[['ID_SPKLU', 'Nama Stasiun', 'UP3']].notna().all(axis=1)
                 & ~df['ID_SPKLU'].duplicated(keep=False))
        mat = df.loc[valid, keys].values

        df['SCORE'] = np.nan
        if valid.any():
            # ================= TOPSIS: Hitung Skor Kelayakan =================
            norm = mat / np.sqrt((mat ** 2).sum(axis=0) + 1e-9)
            weighted = norm * weights
            benefit_idx = [0, 1, 2]  # Transaksi, Pengguna EV, Kapasitas → makin besar makin baik

            ideal_pos = np.zeros(weighted.shape[1])
            ideal_neg = np.zeros(weighted.shape[1])
            for i in range(weighted.shape[1]):
                if i in benefit_idx:
                    ideal_pos[i] = weighted[:, i].max()
                    ideal_neg[i] = weighted[:, i].min()
                else:
                    ideal_pos[i] = weighted[:, i].min()
                    ideal_neg[i] = weighted[:, i].max()

            d_pos = np.sqrt(((weighted - ideal_pos) ** 2).sum(axis=1))
            d_neg = np.sqrt(((weighted - ideal_neg) ** 2).sum(axis=1))
            df.loc[valid, 'SCORE'] = np.divide(d_neg, d_pos + d_neg, out=np.full_like(d_neg, 0.5), where=(d_pos + d_neg) > 0)

        df = buat_rekomendasi(df, valid)
        df['Latitude'] = df['LATITUDE']
        df['Longitude'] = df['LONGITUDE']

        # Urutkan hasil dari skor tertinggi
        df = df.sort_values(by='SCORE', ascending=False)

        # ================= SIMPAN HASIL =================
        ahp_output = {
            "cr": round(float(cr), 6),
            "is_consistent": bool(cr < 0.1),
            "weights": {
                mapping[k]: round(float(w), 6)
                for k, w in zip(keys, weights)
            },
            "radius_km": RADIUS_KM,
            "min_umur_relokasi_eksklusif": MIN_UMUR_RELOKASI,
            "aturan_umur": "Donor utama, cadangan dan pengganti wajib berumur lebih dari 1 tahun",
            "keterangan_biaya": "BIAYA penerima dibandingkan dengan jumlah BIAYARELOKASI donor dan unit pengganti fisik; tanpa tarif per km",
            "toleransi_kapasitas": TOLERANSI_KAPASITAS,
            "radius_pengganti_km": RADIUS_PENGGANTI_KM,
            "keterangan_donor_cadangan": "OPTIMAL hanya jika tidak ada donor POTENSI RELOKASI yang layak dan wajib memiliki pengganti fisik POTENSI RELOKASI",
            "keterangan_pengganti": "Pengganti fisik POTENSI RELOKASI berkapasitas lebih kecil; khusus donor OPTIMAL minimum 50% kapasitas donor dan kebutuhan energi; prioritas radius 25 km, UP3 sama, UP3 lain; pengadaan pengganti baru memerlukan validasi harga terpisah"
        }
        with open('ahp_results.json', 'w') as f:
            json.dump(ahp_output, f, indent=4)
        df.to_json('data_spklu.json', orient='records', indent=4)
        print("SUCCESS")

    except Exception as e:
        print("ERROR:", e)
        with open('ahp_results.json', 'w') as f:
            json.dump({"error": str(e)}, f)
        with open('data_spklu.json', 'w') as f:
            json.dump([], f)

if __name__ == "__main__":
    main()
