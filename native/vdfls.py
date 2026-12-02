import struct, sys, zlib, collections
p = sys.argv[1]
f = open(p, 'rb'); d = f.read()
sig = d[1:9]; ver, n = struct.unpack_from('<II', d, 9)
off = 17; types = collections.Counter(); bytype = collections.Counter(); imgs = []
for i in range(n):
    size, pos = struct.unpack_from('<II', d, off)
    dl = d[off+8]; dr = d[off+9:off+9+dl].decode('latin1')
    nl = d[off+73]; nm = d[off+74:off+74+nl].decode('latin1')
    flags = d[off+138]; ft = struct.unpack_from('<I', d, off+142)[0]
    off += 146
    ext = nm.rsplit('.',1)[-1].lower()
    types[ext] += 1; bytype[ext] += size
    blob = d[pos:pos+size]
    if flags & 1:
        try: blob = zlib.decompress(blob)
        except Exception: pass
    if ext == 'png' and blob[:8] == b'\x89PNG\r\n\x1a\n':
        w, h = struct.unpack('>II', blob[16:24]); imgs.append((w*h*4, w, h, dr+'/'+nm))
print(sig, 'version', ver, 'files', n)
for e,c in types.most_common(): print(f'  .{e}: {c} files, {bytype[e]/1e6:.1f} MB')
imgs.sort(reverse=True)
print('PNG decoded RGBA total: %.1f MB in %d images' % (sum(i[0] for i in imgs)/1e6, len(imgs)))
for i in imgs[:12]: print('  %5dx%-5d %6.1f MB  %s' % (i[1], i[2], i[0]/1e6, i[3]))
