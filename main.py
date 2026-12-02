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
    return pd.read_csv(StringIO(res.text))

# Ambang relatif sementara; kalibrasi dengan data utilisasi aktual.
Q_HIGH = 0.8
Q_LOW = 0.2


RADIUS_KM = 25.0
TOLERANSI_KAPASITAS = 0.20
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
    df['PENGGANTI_LOKASI'] = '-'
    df['STATUS_RELOKASI'] = '-'
    # BIAYA_RELOKASI sudah mencakup pemindahan donor dan pengganti donor.
    # BIAYA pada penerima adalah biaya pengadaan baru; jarak bukan komponen biaya.
    for c in ['LATITUDE', 'LONGITUDE', 'BIAYA_RELOKASI']:
        df[c] = df[c].map(angka) if c in df else np.nan
    # Alias output untuk kompatibilitas dashboard, bukan kolom input wajib.
    df['BIAYA_PENGADAAN_BARU'] = df['BIAYA'].map(angka)
    for c in ['ID_DONOR', 'UP3_DONOR', 'ID_PENGGANTI', 'METODE_TAMBAH_UNIT', 'ALASAN_MATCHING']:
        df[c] = '-'
    for c in ['JARAK_DONOR_KM', 'KAPASITAS_DONOR', 'SELISIH_KAPASITAS_PERSEN', 'PRIORITAS_MATCHING', 'ESTIMASI_BIAYA_RELOKASI', 'PENGHEMATAN', 'JARAK_PENGGANTI_KM', 'KAPASITAS_SETELAH_RELOKASI']:
        df[c] = np.nan
    donors = df[df['REKOMENDASI'].eq('POTENSI RELOKASI')]
    df.loc[donors.index, 'STATUS_RELOKASI'] = 'BELUM DIPASANGKAN'
    receivers = df[df['REKOMENDASI'].eq('TAMBAH UNIT')].sort_values([tx, 'SCORE'], ascending=False)
    used, used_replacement = set(), set()
    for i, rec in receivers.iterrows():
        candidates = []
        unknown = False
        blocked = False
        new = rec['BIAYA']
        for j, donor in donors.iterrows():
            if j in used or donor['Nama Stasiun'] == rec['Nama Stasiun']:
                continue
            ratio = donor['KAPASITAS']/rec['KAPASITAS']
            if not 1-TOLERANSI_KAPASITAS-1e-9 <= ratio <= 1+TOLERANSI_KAPASITAS+1e-9:
                continue
            distance = jarak_km(donor, rec)
            priority = 1 if np.isfinite(distance) and distance <= RADIUS_KM else (2 if donor['UP3'] == rec['UP3'] else 3)
            cost = donor['BIAYA_RELOKASI']
            if not np.isfinite([cost, new]).all() or cost <= 0 or new <= 0:
                unknown = True
                continue
            if cost > new:
                continue
            pool = df[valid & df['REKOMENDASI'].eq('OPTIMAL') & df[tx].gt(0) & ~df.index.isin(used_replacement) & df['Nama Stasiun'].ne(donor['Nama Stasiun'])].copy()
            pool['DIST'] = pool.apply(lambda r: jarak_km(donor, r), axis=1) if not pool.empty else pd.Series(dtype=float)
            pool = pool[pool['DIST'].le(RADIUS_PENGGANTI_KM)]
            if pool.empty:
                blocked = True
                df.loc[j, 'STATUS_RELOKASI'] = 'DITUNDA - CAKUPAN LAYANAN'
                continue
            replacement = pool.sort_values(['DIST', 'SCORE'], ascending=[True, False]).iloc[0]
            candidates.append((priority, distance if np.isfinite(distance) else float('inf'), ratio < 1, abs(ratio-1), cost, donor[tx], donor['SCORE'], str(donor['ID_SPKLU']), j, replacement, distance))
        if not candidates:
            method = 'PERLU VALIDASI BIAYA' if unknown else ('PENGADAAN BARU' if np.isfinite(new) and new > 0 else 'PERLU VALIDASI BIAYA')
            reason = 'Biaya belum lengkap' if method == 'PERLU VALIDASI BIAYA' else ('Donor ekonomis tidak memiliki alternatif layanan' if blocked else 'Tidak ada donor tersedia yang sesuai dan ekonomis')
            df.loc[i, ['METODE_TAMBAH_UNIT', 'ALASAN_MATCHING', 'REKOMENDASI_DETAIL']] = [method, reason, f'TAMBAH UNIT ({method}: {reason})']
            continue
        priority, _, _, _, cost, _, _, _, j, replacement, distance = min(candidates, key=lambda x: x[:8])
        donor = df.loc[j]
        used.add(j)
        used_replacement.add(replacement.name)
        df.loc[i, ['ID_DONOR', 'UP3_DONOR', 'METODE_TAMBAH_UNIT', 'ALASAN_MATCHING']] = [str(donor['ID_SPKLU']), donor['UP3'], 'RELOKASI', 'Usulan; verifikasi teknis, biaya dan cakupan layanan']
        df.loc[i, ['JARAK_DONOR_KM', 'KAPASITAS_DONOR', 'SELISIH_KAPASITAS_PERSEN', 'PRIORITAS_MATCHING', 'ESTIMASI_BIAYA_RELOKASI', 'PENGHEMATAN', 'KAPASITAS_SETELAH_RELOKASI']] = [distance, donor['KAPASITAS'], (donor['KAPASITAS']/rec['KAPASITAS']-1)*100, priority, cost, new-cost, rec['KAPASITAS']+donor['KAPASITAS']]
        df.loc[i, 'REKOMENDASI_DETAIL'] = f"TAMBAH UNIT (Usulan dari: {donor['ID_SPKLU']} - {donor['Nama Stasiun']})"
        df.loc[j, 'REKOMENDASI_DETAIL'] = f"POTENSI RELOKASI (Usulan ke: {rec['ID_SPKLU']} - {rec['Nama Stasiun']})"
        df.loc[j, 'STATUS_RELOKASI'] = 'USULAN - VERIFIKASI TEKNIS DAN CAKUPAN'
        df.loc[j, 'ID_PENGGANTI'] = str(replacement['ID_SPKLU'])
        df.loc[j, 'JARAK_PENGGANTI_KM'] = replacement['DIST']
        df.loc[j, 'PENGGANTI_LOKASI'] = f"{replacement['ID_SPKLU']} - {replacement['Nama Stasiun']} (verifikasi sisa kapasitas, uptime dan konektor)"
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
            "keterangan_biaya": "BIAYA penerima dibandingkan dengan BIAYARELOKASI donor (total pemindahan dan pengganti donor); tanpa tarif per km",
            "toleransi_kapasitas": TOLERANSI_KAPASITAS,
            "radius_pengganti_km": RADIUS_PENGGANTI_KM,
            "keterangan_donor_cadangan": "Tidak menggunakan SPKLU OPTIMAL sebagai donor",
            "keterangan_pengganti": "Kandidat OPTIMAL aktif dalam radius 25 km; wajib verifikasi sisa kapasitas dan uptime"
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
