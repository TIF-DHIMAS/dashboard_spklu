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
        n = len(matrix)
        lambda_max = np.mean(np.dot(matrix, weights) / weights)
        ci = (lambda_max - n) / (n - 1)
        cr = ci / 1.12
        if cr >= 0.1:
            raise Exception("Nilai Consistency Ratio tidak konsisten (≥ 0,1)")

        # ================= BACA DATA SPKLU =================
        df = fetch_csv(URL_DATA)
        df.columns = df.columns.str.strip()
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
            "keterangan_donor_cadangan": "Tidak menggunakan SPKLU OPTIMAL sebagai donor",
            "keterangan_pengganti": "Kandidat OPTIMAL aktif di UP3 yang sama; wajib verifikasi jarak dan kapasitas"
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
