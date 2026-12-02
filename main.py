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


def hitung_skor(donor_df, rec_row):
    d = donor_df.copy()
    # Kapasitas serupa sebagai proksi kompatibilitas, bukan jaminan teknis.
    d['SELISIH_CAP'] = abs(d['KAPASITAS'] - rec_row['KAPASITAS'])
    cap = d['SELISIH_CAP'].max() or 1
    tx = d['RATA2TRANSAKSI'].max() or 1
    d['SKOR_AKHIR'] = 0.6 * d['SELISIH_CAP'] / cap + 0.4 * d['RATA2TRANSAKSI'] / tx
    return d.sort_values(['RATA2TRANSAKSI', 'SKOR_AKHIR', 'SCORE'], kind='stable')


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
    donors = df[df['REKOMENDASI'].eq('POTENSI RELOKASI')]
    df.loc[donors.index, 'STATUS_RELOKASI'] = 'BELUM DIPASANGKAN'
    receivers = df[df['REKOMENDASI'].eq('TAMBAH UNIT')].sort_values([tx, 'SCORE'], ascending=False)
    used = set()
    for i, rec in receivers.iterrows():
        available = donors.loc[~donors.index.isin(used)]
        same = available[available['UP3'].eq(rec['UP3'])]
        pool = same if not same.empty else available
        if pool.empty:
            df.loc[i, 'REKOMENDASI_DETAIL'] = 'TAMBAH UNIT (Usulan pengadaan; tanpa donor)'
            continue
        best = hitung_skor(pool, rec).iloc[0]
        used.add(best.name)
        df.loc[i, 'REKOMENDASI_DETAIL'] = f"TAMBAH UNIT (Usulan dari: {best['ID_SPKLU']} - {best['Nama Stasiun']}, {best['KAPASITAS']} kW)"
        df.loc[best.name, 'REKOMENDASI_DETAIL'] = f"POTENSI RELOKASI (Usulan ke: {rec['ID_SPKLU']} - {rec['Nama Stasiun']}; wajib verifikasi)"
        df.loc[best.name, 'STATUS_RELOKASI'] = 'USULAN - BELUM DISETUJUI'
    # Pengganti adalah alternatif layanan yang tetap beroperasi, bukan donor lain.
    used_replacement = set()
    for j in donors.index:
        origin = df.loc[j]
        pool = df[valid & df['UP3'].eq(origin['UP3']) & df['REKOMENDASI'].eq('OPTIMAL')
                  & df[tx].gt(0) & ~df.index.isin(used | used_replacement)
                  & df['Nama Stasiun'].ne(origin['Nama Stasiun'])]
        if pool.empty:
            df.loc[j, 'PENGGANTI_LOKASI'] = 'Tidak ada kandidat optimal; kaji cakupan layanan sebelum relokasi'
            continue
        replacement = pool.sort_values(['SCORE', tx], ascending=False).iloc[0]
        used_replacement.add(replacement.name)
        df.loc[j, 'PENGGANTI_LOKASI'] = f"Kandidat alternatif: {replacement['ID_SPKLU']} - {replacement['Nama Stasiun']} (verifikasi jarak dan kapasitas)"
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
