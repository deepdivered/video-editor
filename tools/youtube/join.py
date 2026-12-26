"""Joining several recordings into one video, in the order Ed chose (pre-run tick order).

Pure helpers here; steps.ensure_joined runs them in the video-editor container. All clips of one video
must have a picture and a sound track. When every clip has the same codecs, size, frame rate and sample
rate the clips are joined by copying (fast, no loss); otherwise each clip is scaled (letterboxed) to the
first clip's size and frame rate and re-encoded with the same settings the rest of the pipeline uses."""


def _streams(info):
    st = info.get("streams") or []
    v = next((s for s in st if s.get("codec_type") == "video"), None)
    a = next((s for s in st if s.get("codec_type") == "audio"), None)
    return v, a


def _sig(info):
    v, a = _streams(info)
    return (v.get("codec_name"), v.get("width"), v.get("height"), v.get("r_frame_rate"), v.get("pix_fmt"),
            a.get("codec_name"), a.get("sample_rate"), a.get("channels"))


def mode(infos, names=None):
    """"copy" when every clip has the same format, else "encode". ValueError naming a clip with no picture or no sound."""
    for i, info in enumerate(infos):
        v, a = _streams(info)
        if v is None or a is None:
            raise ValueError("%s has no %s track; every clip needs picture and sound to be joined"
                             % ((names or [str(i + 1)])[i], "picture" if v is None else "sound"))
    return "copy" if len({_sig(i) for i in infos}) == 1 else "encode"


def concat_list(paths):
    return "".join("file '%s'\n" % p.replace("'", "'\\''") for p in paths)


def copy_argv(listfile, out):
    return ["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", listfile,
            "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", "-movflags", "+faststart", out]


def _fps(r):
    n, _, d = str(r or "30/1").partition("/")
    try:
        f = float(n) / float(d or 1)
    except (ValueError, ZeroDivisionError):
        f = 30.0
    return ("%g" % round(f, 3)) if f > 0 else "30"


def encode_argv(paths, infos, out):
    v, _ = _streams(infos[0])
    w, h, fps = int(v["width"]), int(v["height"]), _fps(v.get("r_frame_rate"))
    parts = []
    for i in range(len(paths)):
        parts.append("[%d:v:0]scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=%s[v%d]"
                     % (i, w, h, w, h, fps, i))
        parts.append("[%d:a:0]aresample=48000,aformat=channel_layouts=stereo[a%d]" % (i, i))
    parts.append("%sconcat=n=%d:v=1:a=1[v][a]" % ("".join("[v%d][a%d]" % (i, i) for i in range(len(paths))), len(paths)))
    argv = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
    for p in paths:
        argv += ["-i", p]
    return argv + ["-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast",
                   "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out]


def offsets(infos, names):
    t, out = 0.0, []
    for info, n in zip(infos, names):
        d = float((info.get("format") or {}).get("duration") or 0)
        out.append({"name": n, "start": round(t, 3), "dur": d})
        t += d
    return out
