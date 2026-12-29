"""GoW Explorer: buka ISO God of War 1/2, lihat isi PAK, lalu ekstrak."""
import os, struct, threading, tkinter as tk
from tkinter import ttk, filedialog, messagebox

SEC = 2048

def read_at(f, off, n):
    f.seek(off)
    return f.read(n)

def walk(f, rec, base, prefix, out, seen):
    lba, size = struct.unpack_from('<I4xI', rec, 2)
    if (base + lba) in seen:
        return
    seen.add(base + lba)
    data = read_at(f, (base + lba) * SEC, size)
    i = 0
    while i < len(data):
        n = data[i]
        if n == 0:                      # sisa sektor kosong
            i = (i // SEC + 1) * SEC
            continue
        r = data[i:i + n]; i += n
        raw = r[33:33 + r[32]]
        if raw in (b'\0', b'\1'):
            continue
        name = prefix + raw.decode('ascii', 'replace').split(';')[0]
        if r[25] & 2:
            walk(f, r, base, name + '/', out, seen)
        else:
            lba2, size2 = struct.unpack_from('<I4xI', r, 2)
            out[name] = ((base + lba2) * SEC, size2)

def read_iso(f):
    pvd = read_at(f, 16 * SEC, SEC)
    if pvd[1:6] != b'CD001':
        raise ValueError('Bukan ISO9660 (pakai ISO 2048 byte per sektor)')
    files = {}
    walk(f, pvd[156:190], 0, '', files, set())
    total = struct.unpack_from('<I', pvd, 80)[0]
    second = read_at(f, total * SEC, SEC)       # DVD9: layer kedua
    if second[1:6] == b'CD001':
        walk(f, second[156:190], total - 16, 'LAYER2/', files, set())
    return files

def parse_toc(b):
    """Semua salinan: (nama, nomor_part, offset_byte, ukuran, posisi_field_ukuran)."""
    out = []
    count = struct.unpack_from('<I', b)[0]
    if 0 < count < 100000 and 4 + count * 36 <= len(b):     # GoW 2
        base = 4 + count * 36
        for k in range(count):
            name, size, copies, first = struct.unpack_from('<24s3I', b, 4 + k * 36)
            name = name.split(b'\0')[0].decode('ascii', 'replace')
            for c in range(copies):
                pos = struct.unpack_from('<I', b, base + (first + c) * 4)[0]
                out.append((name, pos // 10000000 + 1, (pos % 10000000) * SEC,
                            size, 4 + k * 36 + 24))
        return out
    for i in range(0, len(b) - 23, 24):                     # GoW 1
        name, part, size, sector = struct.unpack_from('<12s3I', b, i)
        name = name.split(b'\0')[0].decode('ascii', 'replace')
        if not name:
            break
        out.append((name, part + 1, sector * SEC, size, i + 16))
    return out

def safe_name(name):
    return name.replace('/', '_').replace('\\', '_')

def short_names(files):
    return {k.split('/')[-1].upper(): v for k, v in files.items()}

def load(path):
    """Semua file ISO ditambah isi PAK: {nama: (offset_di_iso, ukuran)}."""
    with open(path, 'rb') as f:
        files = read_iso(f)
        short = short_names(files)
        skipped = 0
        if 'GODOFWAR.TOC' in short:
            off, size = short['GODOFWAR.TOC']
            seen = set()
            for name, part, pos, n, _ in parse_toc(read_at(f, off, size)):
                if name in seen:
                    continue
                seen.add(name)
                pak = short.get('PART%d.PAK' % part)
                if pak and pos + n <= pak[1]:
                    files['ISI PAK/PART%d/%s' % (part, safe_name(name))] = (pak[0] + pos, n)
                else:
                    skipped += 1
    return files, skipped

def extract(iso, items, dest, progress=lambda i: None):
    with open(iso, 'rb') as f:
        for i, (name, (off, size)) in enumerate(items, 1):
            parts = [p for p in name.split('/') if p not in ('', '.', '..')]
            target = os.path.join(dest, *parts)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            f.seek(off)
            with open(target, 'wb') as o:
                left = size
                while left:
                    chunk = f.read(min(left, 1 << 20))
                    if not chunk:
                        raise IOError('ISO terpotong saat membaca ' + name)
                    o.write(chunk); left -= len(chunk)
            progress(i)

def replace(iso, name, source):
    """Tulis file baru langsung ke ISO. Ukuran dibatasi ruang sektor file lama."""
    with open(source, 'rb') as s:
        data = s.read()
    with open(iso, 'r+b') as f:
        files = read_iso(f)
        writes, sizes = [], []
        if name.startswith('ISI PAK/'):
            short = short_names(files)
            toff, tsize = short['GODOFWAR.TOC']
            key = name.split('/')[-1]
            for n, part, pos, size, field in parse_toc(read_at(f, toff, tsize)):
                if safe_name(n) == key:
                    pak = short.get('PART%d.PAK' % part)
                    if not pak or pos + size > pak[1]:
                        raise ValueError('Salah satu salinan file ada di luar PAK')
                    writes.append((pak[0] + pos, size))
                    sizes.append(toff + field)
        else:
            writes.append(files[name])
        if not writes:
            raise ValueError('File tidak ditemukan')
        room = min((size + SEC - 1) // SEC * SEC for _, size in writes)
        if len(data) > room:
            raise ValueError('File baru terlalu besar: %d byte, batasnya %d byte'
                             % (len(data), room))
        for off, size in writes:
            f.seek(off)
            f.write(data.ljust((max(size, len(data)) + SEC - 1) // SEC * SEC
                               if len(data) > size else size, b'\0'))
        for off in set(sizes):              # ukuran di TOC ikut diperbarui
            f.seek(off)
            f.write(struct.pack('<I', len(data)))
    return len(writes)

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('GoW Explorer'); self.geometry('820x560')
        self.iso, self.files, self.busy = None, {}, False
        bar = ttk.Frame(self, padding=6); bar.pack(fill='x')
        ttk.Button(bar, text='Buka ISO', command=self.open).pack(side='left')
        ttk.Button(bar, text='Ekstrak terpilih', command=self.save).pack(side='left', padx=6)
        ttk.Button(bar, text='Ganti file', command=self.swap).pack(side='left', padx=(0, 6))
        ttk.Label(bar, text='Cari:').pack(side='left')
        self.query = tk.StringVar()
        self.query.trace_add('write', lambda *a: self.fill())
        ttk.Entry(bar, textvariable=self.query).pack(side='left', fill='x', expand=True)
        self.status = ttk.Label(self, text='Buka ISO God of War 1 atau 2', padding=6)
        self.status.pack(side='bottom', fill='x')
        self.tree = ttk.Treeview(self, columns=('size',))
        self.tree.heading('#0', text='Nama'); self.tree.heading('size', text='Ukuran (byte)')
        self.tree.column('size', width=140, stretch=False, anchor='e')
        sb = ttk.Scrollbar(self, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y'); self.tree.pack(fill='both', expand=True)

    def open(self):
        path = filedialog.askopenfilename(filetypes=[('ISO', '*.iso'), ('Semua', '*.*')])
        if not path or self.busy:
            return
        try:
            self.files, skipped = load(path)
        except Exception as e:
            return messagebox.showerror('Gagal', str(e))
        self.iso = path; self.fill()
        note = ', %d entri PAK dilewati' % skipped if skipped else ''
        self.status['text'] = '%d file%s' % (len(self.files), note)

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        q = self.query.get().lower()
        for name in sorted(self.files):
            if q not in name.lower():
                continue
            parts, parent = name.split('/'), ''
            for k in range(len(parts)):
                iid = '/'.join(parts[:k + 1])
                if not self.tree.exists(iid):
                    leaf = k == len(parts) - 1
                    self.tree.insert(parent, 'end', iid=iid, text=parts[k], open=bool(q),
                                     values=(self.files[name][1],) if leaf else ())
                parent = iid

    def swap(self):
        picked = self.tree.selection()
        if self.busy or len(picked) != 1 or picked[0] not in self.files:
            return messagebox.showinfo('Ganti file', 'Pilih satu file dulu')
        source = filedialog.askopenfilename(title='Pilih file pengganti')
        if not source or not messagebox.askyesno('Ganti file',
                'ISO akan diubah langsung. Sudah punya cadangan?'):
            return
        try:
            n = replace(self.iso, picked[0], source)
            self.files, _ = load(self.iso)
        except Exception as e:
            return messagebox.showerror('Gagal', str(e))
        self.fill()
        self.status['text'] = 'Berhasil diganti (%d salinan)' % n

    def save(self):
        picked = self.tree.selection()
        if self.busy or not picked:
            return
        items = [(n, v) for n, v in self.files.items()
                 if any(n == p or n.startswith(p + '/') for p in picked)
                 and self.tree.exists(n)]
        dest = filedialog.askdirectory()
        if not dest or not items:
            return
        self.busy, state = True, {'done': 0, 'error': None}
        def work():
            try:
                extract(self.iso, items, dest, lambda i: state.update(done=i))
            except Exception as e:
                state['error'] = str(e)
        t = threading.Thread(target=work, daemon=True); t.start()
        def poll():
            self.status['text'] = 'Mengekstrak %d/%d' % (state['done'], len(items))
            if t.is_alive():
                return self.after(200, poll)
            self.busy = False
            if state['error']:
                messagebox.showerror('Gagal', state['error'])
            else:
                self.status['text'] = 'Selesai: %d file' % len(items)
        poll()

if __name__ == '__main__':
    App().mainloop()
