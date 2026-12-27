import { useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  ArrowLeftIcon, ArrowRightIcon, DownloadSimpleIcon, ImagesIcon,
  MagnifyingGlassPlusIcon, PlayIcon, XIcon,
} from '@phosphor-icons/react';
import { clipSource, lessonClips, lessonSteps, mediaRoot, screenshotSizes } from '../content/lesson-media.js';
import './LessonDemo.css';

export function WikiFigure({ src, alt, compact = false }) {
  const dialog = useRef(null);
  const [open, setOpen] = useState(false);
  const [width, height] = screenshotSizes[src.split('/').pop().split('.')[0]] || [];
  return (
    <span className="wiki-figure">
      <button type="button" className="wiki-image" aria-label={'放大查看 · ' + alt}
        onClick={() => { setOpen(true); dialog.current.showModal(); }}>
        <img src={src} alt={alt} width={width} height={height} loading={compact ? 'eager' : 'lazy'} />
        <MagnifyingGlassPlusIcon size={18} aria-hidden="true" />
      </button>
      {!compact && <span className="wiki-caption">{alt}</span>}
      {createPortal(
        <dialog className="wiki-lightbox" aria-label={alt} ref={dialog}
          onClick={event => { if (event.target === dialog.current) dialog.current.close(); }}
          onClose={() => setOpen(false)}>
          <div>
            <span>{alt}</span>
            <button type="button" aria-label="关闭大图" onClick={() => dialog.current.close()}><XIcon size={20} /></button>
          </div>
          {open && <div className="wiki-zoom"><img src={src} alt={alt} /></div>}
        </dialog>, document.body,
      )}
    </span>
  );
}

function LessonGallery() {
  const [index, setIndex] = useState(0);
  const [image, title, caption] = lessonSteps[index];
  const last = index === lessonSteps.length - 1;
  return (
    <div className="lesson-walk">
      <div className="lesson-slide">
        <WikiFigure src={mediaRoot + image + '.webp'} alt={title} compact />
      </div>
      <div className="lesson-steps">
        <button type="button" disabled={!index} onClick={() => setIndex(index - 1)} aria-label="上一步"><ArrowLeftIcon /></button>
        <strong aria-live="polite"><span>{index + 1} / {lessonSteps.length}</span> {title}</strong>
        <button type="button" onClick={() => setIndex(last ? 0 : index + 1)}>
          {last ? '重看' : '下一步'} <ArrowRightIcon />
        </button>
      </div>
      <p>{caption}</p>
    </div>
  );
}

function LessonVideo({ clip }) {
  const video = useRef(null);
  const [started, setStarted] = useState(false);
  const [failed, setFailed] = useState(false);
  const guide = Boolean(clip.chapters);

  function playAt(time) {
    const player = video.current;
    player.currentTime = time;
    player.play().catch(error => {
      if (error.name !== 'AbortError') setFailed(true);
    });
  }

  return (
    <>
      <div className="lesson-display">
        <video ref={video} aria-label={'花朵 · ' + clip.label} playsInline controls={started}
          preload="metadata" poster={mediaRoot + 'poster-' + (clip.poster || clip.file) + '.webp'} src={clipSource(clip.file)}
          onPlaying={() => setStarted(true)} onEnded={() => setStarted(false)} onError={() => setFailed(true)}>
          <track kind="captions" label={guide ? '操作说明与英文旁白' : 'English'} srcLang={guide ? 'zh' : 'en'}
            src={mediaRoot + (guide ? 'flower-guide.vtt' : 'flower-original.vtt')} />
        </video>
        {failed ? <a className="lesson-fallback" href={clipSource(clip.file)} download>无法播放，下载视频查看</a>
          : !started && <button className="lesson-play" type="button" aria-label={'播放' + clip.label}
            onClick={() => playAt(0)}>
            <PlayIcon size={24} weight="fill" aria-hidden="true" />
            <span>{guide ? '01:01.5' : '00:12.5'}</span>
          </button>}
      </div>
      {guide ? <div className="lesson-chapters" role="group" aria-label="跳到演示步骤">
        {clip.chapters.map(([time, title]) => (
          <button key={time} type="button" disabled={failed} onClick={() => playAt(time)}>
            <span>00:{String(time).padStart(2, '0')}</span>{title}
          </button>
        ))}
      </div> : <p aria-live="polite">{clip.note}</p>}
    </>
  );
}

export default function LessonDemo({ slug }) {
  const [view, setView] = useState(0);
  const clips = lessonClips[slug];
  const clip = clips[view];
  const downloads = slug === 'start'
    ? [['英文原片', clipSource('source')], ['校对成片', clipSource('final')], ['双语 SRT', mediaRoot + 'flower-translated.srt']]
    : [[clip.label + ' · MP4', clipSource(clip.file)]];
  return (
    <div className="lesson">
      <div className="lesson-choices" role="group" aria-label={slug === 'start' ? '示例与演示' : '对比字幕样式'}>
        {clips.map(({ label }, index) => (
          <button key={label} type="button" aria-pressed={view === index} onClick={() => setView(index)}>{label}</button>
        ))}
        {slug === 'start' && <button type="button" aria-pressed={!clip} onClick={() => setView(clips.length)}>
          <ImagesIcon size={17} aria-hidden="true" />分步图解
        </button>}
      </div>
      {clip ? <LessonVideo key={clip.file} clip={clip} /> : <LessonGallery />}
      <div className="lesson-downloads">
        {downloads.map(([label, href]) => <a key={label} href={href} download aria-label={'下载' + label}>
          <DownloadSimpleIcon size={16} aria-hidden="true" />{label}
        </a>)}
      </div>
    </div>
  );
}
