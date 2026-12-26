import { useLayoutEffect, useRef, useState } from 'react'
import { ArrowUp, ArrowDown, Copy, Trash2, Check, Expand } from 'lucide-react'
import { Dialog } from '../common'
import { endpoint, type Item } from '../projects'
import { number, type DraftRect } from './Canvas'
import { ratios, type Session, type Selection } from './session'
import { pixels, type Size, type Rect } from './geometry'
export const group = (x: Item) => (x.shared ? '公共源图' : x.source_group || x.word || '主素材集')
export function Coordinates({
  image,
  initial,
  save,
  close,
}: {
  image: Size
  initial?: Rect
  save: (r: Rect) => void
  close: () => void
}) {
  return (
    <Dialog title={initial ? '精调选区' : '输入坐标新建选区'} close={close}>
      <form
        className="body"
        onSubmit={(e) => {
          e.preventDefault()
          const data = new FormData(e.currentTarget)
          const rect = {
            x: Number(data.get('x')),
            y: Number(data.get('y')),
            w: Number(data.get('w')),
            h: Number(data.get('h')),
          }
          if (rect.x + rect.w > image.w || rect.y + rect.h > image.h) {
            e.currentTarget.querySelector('p')!.textContent = '选区超出原图，请调整坐标或尺寸'
            return
          }
          save(rect)
          close()
        }}
      >
        原图 {image.w} × {image.h} px
        <div className="coords">
          {(['x', 'y', 'w', 'h'] as const).map((k, i) => (
            <label key={k}>
              {['X', 'Y', '宽', '高'][i]}
              <input
                type="number"
                name={k}
                min={i < 2 ? 0 : 1}
                max={i % 2 ? image.h : image.w}
                defaultValue={initial?.[k] ?? (i < 2 ? 0 : undefined)}
                required
              />
            </label>
          ))}
        </div>
        <p role="alert" />
        <button className="primary">应用坐标</button>
      </form>
    </Dialog>
  )
}
function Preview({
  src,
  status,
  title,
}: {
  title: string
  src: string
  status: (v: string) => void
}) {
  const [ready, set] = useState<boolean>(),
    [large, enlarge] = useState(false)
  useLayoutEffect(() => {
    status(ready ? '' : '已保存 · 预览待更新')
    return () => status('')
  }, [ready, status])
  if (ready === false)
    return (
      <div className="crop-preview">
        预览未更新<button onClick={() => set(undefined)}>重试预览</button>
      </div>
    )
  return (
    <>
      <button
        className="crop-preview"
        disabled={!ready}
        aria-label="放大裁切预览"
        onClick={() => enlarge(true)}
      >
        <img src={src} alt="打标裁切预览" onLoad={() => set(true)} onError={() => set(false)} />
        {ready ? <Expand /> : <span>正在生成裁切预览</span>}
      </button>
      {large && (
        <Dialog title={title} close={() => enlarge(false)}>
          <img className="expanded-crop" alt="放大裁切图" src={src} />
        </Dialog>
      )}
    </>
  )
}
function aspect([w, h]: number[]) {
  function gcd(a: number, b: number): number {
    return b ? gcd(b, a % b) : a
  }
  const d = gcd(w, h)
  return w / d + ':' + h / d
}
export function Inspector({
  s,
  items,
  draft,
  effective: rect,
  source,
  update,
  add,
  remove,
  coordinates,
  focus,
  copy,
  previewState,
}: {
  s: Session
  items: Item[]
  draft?: DraftRect
  effective?: Rect
  source: string
  update: (r: Selection) => void
  add: (r: Rect) => void
  remove: () => void
  coordinates: () => void
  focus: (r: Selection, smooth?: boolean) => void
  copy: () => void
  previewState: (v: string) => void
}) {
  const { rows, active } = s.current,
    i = rows.findIndex((r) => r.crop_id === active),
    row = rows[i]
  const image = { w: s.frame.width, h: s.frame.height }
  const outer = draft ?? (row && pixels(row.box, image))
  const receipt = !s.dirty && !draft ? s.frame.crops.find((c) => c.crop_id === active) : undefined
  const [target, choose] = useState('vision')
  const list = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    list.current?.querySelector('[aria-pressed=true]')?.scrollIntoView?.({ block: 'nearest' })
  }, [active, i])
  function reorder(delta: number) {
    const result = rows.slice()
    result.splice(i, 1)
    result.splice(i + delta, 0, row)
    s.edit(result, active)
  }
  function owner(r: Selection) {
    const item = s.owner(r, items)
    if (!item) return '归属待核对'
    return (item.excluded ? '已排除 · ' : '') + group(item)
  }
  const full = { x: 0, y: 0, ...image }
  const src =
    receipt &&
    endpoint(s.pid) +
      '/crops/' +
      encodeURIComponent(receipt.crop_id) +
      '/image?crop_version=' +
      encodeURIComponent(receipt.crop_version) +
      '&target=' +
      target
  return (
    <section className="crop-info" inert={s.leaving}>
      <h2>
        选区 <small>{rows.length}</small>
      </h2>
      <div ref={list} className="crop-list">
        {rows.map((r, index) => (
          <button
            key={r.crop_id}
            aria-pressed={!draft?.fresh && i === index}
            onClick={() => s.select(r.crop_id)}
            onDoubleClick={() => focus(r, true)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                focus(r)
              }
              if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                e.preventDefault()
                const n = index + (e.key === 'ArrowDown' ? 1 : -1)
                if (rows[n]) {
                  s.select(rows[n].crop_id)
                  list.current?.children[n]?.scrollIntoView?.({ block: 'nearest' })
                  ;(list.current?.children[n] as HTMLElement)?.focus()
                }
              }
            }}
          >
            <b>{number(index)}</b>
            <span>
              {s.frame.crops.find((c) => c.crop_id === r.crop_id)?.legacy_full ? '已有整图 · ' : ''}
              {owner(r)}
            </span>
            <small>{r.ratio}</small>
            {i === index && <Check />}
          </button>
        ))}
      </div>
      {row ? (
        <div className="row">
          <button title="复制选区" aria-label="复制选区" onClick={copy}>
            <Copy />
          </button>
          <button title="上移" aria-label="上移" disabled={!i} onClick={() => reorder(-1)}>
            <ArrowUp />
          </button>
          <button
            title="下移"
            aria-label="下移"
            disabled={i === rows.length - 1}
            onClick={() => reorder(1)}
          >
            <ArrowDown />
          </button>
          <button title="删除选区" aria-label="删除选区" onClick={remove}>
            <Trash2 />
          </button>
        </div>
      ) : (
        <>
          <p>待确认 · 尚无样本</p>
          <button className="primary" onClick={() => add(full)}>
            使用整图
          </button>
        </>
      )}
      <h3>
        {receipt
          ? target === 'train'
            ? '训练输出'
            : '打标模型实际可见裁切图'
          : rect
            ? '构图草稿'
            : '裁切预览'}
      </h3>
      {receipt?.excluded ? (
        <div className="crop-preview">已排除，不参与打标与训练</div>
      ) : src ? (
        <Preview
          title={target === 'train' ? '训练输出' : '打标模型实际可见裁切图'}
          status={previewState}
          key={src}
          src={src}
        />
      ) : (
        <div className="crop-preview">
          {rect ? (
            <svg viewBox={[rect.x, rect.y, rect.w, rect.h].join(' ')}>
              <svg
                style={{ width: rect.w, height: rect.h }}
                x={rect.x}
                y={rect.y}
                width={rect.w}
                height={rect.h}
                overflow="hidden"
              >
                <image href={source} x={-rect.x} y={-rect.y} width={image.w} height={image.h} />
              </svg>
            </svg>
          ) : (
            <small>{outer ? '待保存后核对取景' : '确认选区后显示实际裁切图'}</small>
          )}
        </div>
      )}
      {draft?.fresh ? (
        <b>新选区 {number(rows.length)} · 草稿</b>
      ) : (
        row && (
          <>
            <div>
              <b>
                选区 {number(i)} · {owner(row)}
              </b>
              {receipt && !receipt.excluded && (
                <p>
                  {(target === 'vision' ? receipt.vision : receipt.train).join(' × ')} px ·{' '}
                  {aspect(target === 'vision' ? receipt.vision : receipt.train)}
                  <br />
                  训练输出 {receipt.train.join(' × ')}
                </p>
              )}
            </div>
            <label>
              输出目标
              <select value={target} onChange={(e) => choose(e.target.value)}>
                <option value="vision">视觉 API</option>
                <option value="blip">BLIP</option>
                <option value="train">训练</option>
              </select>
            </label>
            <label>
              取景比例
              <select value={row.ratio} onChange={(e) => update({ ...row, ratio: e.target.value })}>
                {ratios.map((r) => (
                  <option key={r}>{r}</option>
                ))}
              </select>
            </label>
            <label>
              目标尺寸
              <select
                value={row.res}
                onChange={(e) => update({ ...row, res: Number(e.target.value) })}
              >
                {Array.from({ length: 81 }, (_, i) => 256 + i * 16).map((n) => (
                  <option key={n} value={n}>
                    {n} px
                  </option>
                ))}
              </select>
            </label>
            <button onClick={coordinates}>
              精调坐标 · {outer.w} × {outer.h}
            </button>
            <button onClick={() => update({ ...row, box: [0, 0, 1, 1], ratio: '原比例' })}>
              仅将选区 {number(i)} 重置为整图
            </button>
          </>
        )
      )}
    </section>
  )
}
