"""Native Qt trace viewport. The paths below are never calculation or export inputs."""
from __future__ import annotations

from math import ceil, floor, isfinite, log10
import numpy as np
from PySide6.QtCore import Qt, QRectF, QPointF, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPainterPath
from PySide6.QtWidgets import QWidget, QSizePolicy

from ..desktop.units import normalize, dimension, normalize_method
from ..desktop.analysis import calibration_axes

try:
    from pyqtgraph import arrayToQPath
except ImportError:
    arrayToQPath = None

COLORS = ('#247398', '#138579', '#a36a33', '#816296', '#476aa5', '#bb595b', '#657e4e', '#577d8e')
INK, GRID, ACCENT = '#354e5e', '#e2ebf0', '#126c79'
CENTER = Qt.AlignmentFlag.AlignCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


def unit_text(value):
    unit = normalize(value)
    return 'µ' + unit[1:] if unit in ('uA', 'uV', 'uM') else unit or '未标单位'


def number(value, digits=8):
    if value is None:
        return '—'
    if isinstance(value, (float, np.floating)):
        return f'{value:.{digits}g}' if isfinite(value) else '—'
    return str(value)


def _extent(low, high, padding=.065):
    if not (isfinite(low) and isfinite(high)):
        raise ValueError('当前坐标不能绘制')
    span = (high-low)*padding if low < high else max(abs(low)*.05, 1e-12)
    if not isfinite(high-low+2*span) or low-span >= high+span:
        raise ValueError('当前坐标超出预览范围')
    return low-span, high+span


def _ticks(lo, hi, n):
    ideal = (hi-lo)/max(1,n)
    if ideal <= 0:
        return [lo, hi]
    power = 10. ** floor(log10(ideal))
    step = min((p*power for p in (1., 2., 2.5, 5., 10.)), key=lambda p: abs(p-ideal))
    if not (step>0 and isfinite(step) and isfinite(lo/step) and isfinite(hi/step)):
        return [lo,hi]
    start, stop = ceil(lo/step-1e-10), floor(hi/step+1e-10)
    return [i*step for i in range(start,stop+1)] if 0 <= stop-start < 100 else [lo,hi]


def _tick_text(ticks):
    for digits in (5,7,9,12,15,17):
        texts=[number(float(x),digits) for x in ticks]
        if len(set(texts)) == len(texts):
            break
    return texts


class Trace:
    """Immutable display copy and bounds. Never sort a loop or bridge a missing observation."""
    def __init__(self, source):
        self.x = np.array(source['x'], dtype=np.float64)
        self.y = np.array(source['y'], dtype=np.float64)
        if len(self.x) != len(self.y) or self.x.ndim != 1 or self.y.ndim != 1:
            raise ValueError('曲线的列长度不一致。')
        self.x.flags.writeable = self.y.flags.writeable = False
        self.valid = np.isfinite(self.x) & np.isfinite(self.y)
        self.ordered = bool(np.isfinite(self.x).all() and (self.x[1:] >= self.x[:-1]).all())
        self.complete = bool(self.valid.all())
        self.xmin = self.x[self.valid].min() if self.valid.any() else np.inf
        self.xmax = self.x[self.valid].max() if self.valid.any() else -np.inf
        self.ymin = self.y[self.valid].min() if self.valid.any() else np.inf
        self.ymax = self.y[self.valid].max() if self.valid.any() else -np.inf
        self.grid = self.x if self.complete else self.x[self.valid]

    def nearest(self, value):
        if not self.grid.size:
            return None
        if not self.ordered:
            return float(self.grid[np.abs(self.grid-value).argmin()])
        i=int(np.searchsorted(self.grid,value))
        if not i:
            return float(self.grid[0])
        if i == len(self.grid) or value-self.grid[i-1] <= self.grid[i]-value:
            i -= 1
        return float(self.grid[i])

    def window(self, lo, hi, budget):
        """Both boundary neighbors, bin first/last/min/max and every gap edge. No averaging."""
        x, y = self.x, self.y
        if not self.ordered:
            return x,y
        i = int(np.searchsorted(x,lo))
        j = int(np.searchsorted(x,hi,side='right'))
        begin,stop=max(0,i-1),min(len(x),j+1)
        if stop-begin <= budget:
            return x[begin:stop],y[begin:stop]
        # Do not let an off-screen boundary sample win min/max over a visible
        # bin. Keep those neighbours only for line clipping/continuity.
        size = max(2, ceil((j-i) / max(1,(budget-2)//4)))
        blocks = (j-i)//size
        end = i + blocks*size
        yy=y[i:end].reshape((blocks,size))
        base=np.arange(i,end,size)
        if self.complete:
            a,b=yy.argmin(axis=1),yy.argmax(axis=1)
            ids=np.concatenate((base,base+a,base+b,base+size-1))
        else:
            vv=self.valid[i:end].reshape((blocks,size))
            a=np.where(vv,yy,np.inf).argmin(axis=1)
            b=np.where(vv,yy,-np.inf).argmax(axis=1)
            edges=np.flatnonzero(self.valid[i+1:j]!=self.valid[i:j-1])+i
            ids=np.concatenate((base,base+a,base+b,base+size-1,edges,edges+1))
        if end<j:
            # A long last partial bin is reduced independently of the preceding bins.
            tail=y[end:j]
            valid=self.valid[end:j]
            extra=[end,j-1,end+np.where(valid,tail,np.inf).argmin(),end+np.where(valid,tail,-np.inf).argmax()]
            ids=np.concatenate((ids,extra))
        ids=np.unique(np.concatenate((ids,[begin,stop-1])))
        return x[ids],y[ids]


def _path(x,y):
    if arrayToQPath is not None:
        return arrayToQPath(x,y,connect='finite')
    result=QPainterPath()
    move=True
    for px,py in zip(x,y):
        if isfinite(px) and isfinite(py):
            (result.moveTo if move else result.lineTo)(float(px),float(py))
            move=False
        else:
            move=True
    return result


class InteractiveChart(QWidget):
    """Time-series exploration and fit/residual inspection from immutable service results."""
    intervalChanged=Signal(float,float)
    feedback=Signal(str)
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('chartCanvas')
        self.setMinimumSize(200,125)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.cache={}
        self.color_index={}
        self.lines=[]
        self.reference=None
        self.start=self.end=None
        self._extent=self.view=(0.,1.)
        self.yrange=self.plot_yrange=(0.,1.)
        self.is_rescaled=False
        self.method=''
        self._buffer=None
        self._rect=QRectF(50,28,200,100)
        self.drag=None
        self.fit=None
        self.snap=True
        self.window_editable=True
        self._frozen_frame=None
        self.error='导入数据后，勾选曲线进行分析。'
        self.trace_count=0
        self.display_count=0

    def plot_rect(self):
        return QRectF(self._rect)

    def set_data(self,lines,selected_ids,visible_ids,start=None,end=None):
        self.fit=None
        self.drag=None
        self.reference=None
        self.start,self.end=start,end
        selected,visible=set(selected_ids),set(visible_ids)
        previous=[(row['id'],id(trace)) for row,trace,_,_ in self.lines]
        self.lines=[]
        self.trace_count=self.display_count=0
        self.color_index = {s['id']: i for i,s in enumerate(lines)}
        keys = set(self.color_index)
        self.cache={k:v for k,v in self.cache.items() if k in keys}
        self.error='没有可见曲线。勾选“可见”以显示。' if lines else '导入仪器数据后，可在此拖动选窗。'
        axes=set()
        for i,d in enumerate(lines):
            key=d['id']
            if key not in visible:
                continue
            axes.add((normalize(d.get('x_unit')),normalize(d.get('y_unit')),
                      normalize_method(d.get('method'))))
            if len(axes)>1:
                self.error='可见曲线的方法或轴单位不同。请仅显示同组曲线。'
                self.lines=[]; self.reference=None
                break
            cached=self.cache.get(key)
            if cached is None or cached[0] is not d['x'] or cached[1] is not d['y']:
                cached=self.cache[key]=(d['x'],d['y'],Trace(d))
            trace=cached[2]
            if not trace.grid.size:
                continue
            self.lines.append((d,trace,i,key in selected))
            if key in selected and self.reference is None:
                self.reference=trace
        if self.lines:
            self.xunit,self.yunit,self.method=next(iter(axes))
            self.error=''
            low = float(min(t.xmin for _,t,_,_ in self.lines))
            high = float(max(t.xmax for _,t,_,_ in self.lines))
            try:
                self._extent = _extent(low,high,0.)
                self.yrange = _extent(float(min(t.ymin for _,t,_,_ in self.lines)),
                                      float(max(t.ymax for _,t,_,_ in self.lines)))
            except (ArithmeticError, ValueError) as exc:
                self.error = str(exc)
                self.lines = []
                self.reference = None
                self._invalidate()
                return
            if previous != [(row['id'],id(trace)) for row,trace,_,_ in self.lines]:
                self.view=self._extent
        self._invalidate()

    def set_window_editable(self, editable):
        editable=bool(editable)
        if self.window_editable==editable:
            return
        if self.drag and not editable:
            self._cancel_drag()
        if editable:
            self._frozen_frame=None
            self.update()
        elif (self.isVisible() and not self.fit and not self.error
              and sum(len(trace.x) for _,trace,_,_ in self.lines)>=100_000):
            # Take one faithful image before the Python analysis worker starts.
            # Rasterizing hundreds of traces concurrently with a CPU-bound job
            # can stall the UI despite the worker being in another thread.
            frame=self.grab()
            if not frame.isNull():
                self._frozen_frame=frame
                self.setToolTip('正在计算：暂保留提交时的图形快照，计算完成后恢复缩放和平移。')
        if editable:
            self.setToolTip('')
        self.window_editable=editable

    def _cancel_drag(self):
        if self.drag:
            _,_,a,b,view=self.drag
            self.drag=None
            self.view=view
            self.set_window(a,b)
            self._invalidate()
            self.unsetCursor()

    def keyPressEvent(self, event):
        key=event.key()
        if key==Qt.Key.Key_Escape and self.drag:
            self._cancel_drag()
            event.accept()
        elif key==Qt.Key.Key_Home:
            self.reset_zoom()
            event.accept()
        elif key in (Qt.Key.Key_Plus,Qt.Key.Key_Equal,Qt.Key.Key_Minus):
            self.zoom(1.25 if key==Qt.Key.Key_Minus else .8)
            event.accept()
        elif key in (Qt.Key.Key_Left,Qt.Key.Key_Right):
            self.pan(-.15 if key==Qt.Key.Key_Left else .15)
            event.accept()
        else:
            super().keyPressEvent(event)

    def set_fit(self, fit):
        self.drag=None
        self.fit=fit
        self.error='' if fit else '没有当前有效标曲，请先更新统计并拟合。'
        self._invalidate()

    def set_window(self,start,end):
        self.start,self.end=start,end
        self.update()

    def _invalidate(self):
        self._buffer=None
        self.update()

    def resizeEvent(self,event):
        self._buffer=None
        super().resizeEvent(event)

    def _axis_labels(self,a,b):
        xu,yu=unit_text(a),unit_text(b)
        x={'time':'时间','voltage':'电位','current':'电流'}.get(dimension(a),'X')
        y={'voltage':'电位','current':'电流'}.get(dimension(b),'响应')
        return f'{x} ({xu})', f'{y} ({yu})'

    def _axis(self,p,rect,xb,yb,xlabel,ylabel,last=True,zero=False,calibration=False):
        l,t,w,h=rect.left(),rect.top(),rect.width(),rect.height()
        dx,dy=xb[1]-xb[0],yb[1]-yb[0]
        X=lambda z:l+(z-xb[0])/dx*w
        Y=lambda z:t+h-(z-yb[0])/dy*h
        ticks=_ticks(*xb,max(2,min(12,int(w/70))))
        text=_tick_text(ticks)
        rightmost=-np.inf
        for v,label in zip(ticks,text):
            px=float(X(v))
            p.setPen(QColor(GRID))
            p.drawLine(QPointF(px,t),QPointF(px,t+h))
            if last:
                tw=p.fontMetrics().horizontalAdvance(label)+10
                x0=max(0.,min(self.width()-tw,px-tw/2))
                if x0>=rightmost+3:
                    p.setPen(QColor(INK))
                    p.drawText(QRectF(x0,t+h+2,tw,17),CENTER,label)
                    rightmost=x0+tw
        # At small heights, force endpoints if a nice grid has fewer than two
        # legible ticks. Do not let a lone zero imply a residual scale.
        yt=_ticks(*yb,max(2 if calibration or zero else 1,min(10,int(h/26))))
        if calibration and (len(yt)<2 or (yt[-1]-yt[0])/dy*h<18):
            yt=list(yb)
        if zero:
            if 0. not in yt:
                yt=sorted([0., *yt])
            if not any(v!=0. for v in yt):
                yt=[yb[0], 0., yb[1]]
        ytext=_tick_text(yt)
        topmost=np.inf
        for v,label in zip(yt,ytext):
            py=float(Y(v))
            p.setPen(QPen(QColor('#8199a6'),1,Qt.PenStyle.DashLine) if zero and v==0 else QPen(QColor(GRID)))
            p.drawLine(QPointF(l,py),QPointF(l+w,py))
            if py+17<=topmost:
                p.setPen(QColor(INK))
                p.drawText(QRectF(4,py-10,l-11,20),RIGHT,label)
                topmost=py
        p.setPen(QColor('#97acb7'))
        p.drawLine(QPointF(l,t),QPointF(l,t+h))
        p.drawLine(QPointF(l,t+h),QPointF(l+w,t+h))
        p.setPen(QColor(INK))
        if last:
            p.drawText(QRectF(l,t+h+17,w,15),CENTER,xlabel)
        p.drawText(QRectF(8,max(0.,t-20),self.width()-16,18),LEFT,ylabel)
        return X,Y

    def _base(self,p):
        font=p.font(); font.setPixelSize(11); p.setFont(font)
        p.setPen(QColor(INK))
        if self.error:
            p.drawText(QRectF(8,8,self.width()-16,self.height()-16),CENTER | Qt.TextFlag.TextWordWrap,self.error)
            return
        if self.fit:
            self._fit_graph(p)
            return
        xt,yt=self._axis_labels(self.xunit,self.yunit)
        # Render-only viewport bounds. Decimation retains bin extrema and gap
        # edges; a second small mask excludes off-screen boundary neighbours.
        # Looped X sequences must retain original order and use full Y scale.
        budget=max(192,min(4096,int(max(50,self.width()-90)*(2 if len(self.lines)>25 else 3.5))))
        clipped=[(*line.window(*self.view,budget),i,checked) for _,line,i,checked in self.lines]
        yrange=self.yrange
        self.is_rescaled=False
        if self.view != self._extent and all(line.ordered for _,line,_,_ in self.lines):
            lo, hi = self.view
            minima,maxima=[],[]
            for xx,yy,_,_ in clipped:
                local=yy[(xx>=lo) & (xx<=hi) & np.isfinite(yy)]
                if local.size:
                    minima.append(float(local.min()))
                    maxima.append(float(local.max()))
            if minima:
                yrange=_extent(min(minima),max(maxima))
                self.is_rescaled=yrange!=self.yrange
        self.plot_yrange=yrange
        ylabels=_tick_text(_ticks(*yrange,max(1,min(10,int((self.height()-74)/36)))))
        left=max(50,max([p.fontMetrics().horizontalAdvance(s)+14 for s in ylabels] or [0]))
        rect=self._rect=QRectF(left,34,max(12,self.width()-left-18),max(40,self.height()-74))
        X,Y=self._axis(p,rect,self.view,yrange,xt,yt)
        p.save()
        p.setClipRect(rect.adjusted(-1,-1,1,1))
        reduced=0
        count=sum(len(line.x) for _,line,_,_ in self.lines)
        p.setRenderHint(QPainter.RenderHint.Antialiasing,len(self.lines)<32)
        for xx,yy,i,checked in clipped:
            reduced+=len(xx)
            if not len(xx):
                continue
            c=QColor(COLORS[i%len(COLORS)])
            c.setAlpha(225 if checked else 76)
            pen=QPen(c,1.35 if len(self.lines)<=20 else 1.0,
                     Qt.PenStyle.SolidLine if checked else Qt.PenStyle.DashLine)
            if len(clipped)>=32:
                # Dense overlays stay one device pixel wide. At 125/150% DPI a
                # logical-width pen otherwise takes Qt's expensive wide-stroke
                # path for every segment, even with antialiasing disabled.
                pen.setCosmetic(True)
            p.setPen(pen)
            if len(xx)==1 and isfinite(yy[0]):
                p.drawEllipse(QPointF(float(X(xx[0])),float(Y(yy[0]))),2.,2.)
            else:
                p.drawPath(_path(X(xx),Y(yy)))
        self.trace_count=count
        self.display_count=reduced
        p.restore()
        p.setPen(QColor('#617988'))
        txt=f'可见 {len(self.lines)} 条 · 视图 {reduced:,} / {count:,} 点'
        if self.is_rescaled:
            txt='局部纵轴 · '+txt
        if p.fontMetrics().horizontalAdvance(txt)+p.fontMetrics().horizontalAdvance(yt)+32 < self.width():
            p.drawText(QRectF(0,0,self.width()-12,20),RIGHT,txt)

    def _fit_graph(self,p):
        f=self.fit
        axis=calibration_axes(f)
        x=np.asarray(f['x'],float)
        y=np.asarray(f['y'],float)
        pred=np.asarray(f['fitted'],float)
        res=np.asarray(f['residuals'],float)
        xb=_extent(float(x.min()),float(x.max()),.055)
        yb=_extent(float(min(y.min(),pred.min())),float(max(y.max(),pred.max())),.1)
        limit=float(np.max(np.abs(res)))
        rb=(-limit*1.14,limit*1.14) if limit else (-1.,1.)
        label='浓度 ('+unit_text(axis['x_unit'])+')' if axis['x_unit'] else axis['x_label']
        unit=unit_text(axis['y_unit'])
        ys=_tick_text(_ticks(*yb,max(2,int((self.height()-80)*.64/26))))+_tick_text(
            _ticks(*rb,max(2,int((self.height()-80)*.36/26))))
        ys+=_tick_text([*yb,*rb])
        left=max(50,max([p.fontMetrics().horizontalAdvance(s)+15 for s in ys] or [0]))
        w=max(20,self.width()-left-18)
        short=self.height()<190
        top,gap=(20,21) if short else (27,26)
        h=max(35,self.height()-top-gap-34)
        fraction=.57 if short else .64
        rect=self._rect=QRectF(left,top,w,h*fraction)
        lower=QRectF(left,rect.bottom()+gap,w,h*(1-fraction))
        X,Y=self._axis(p,rect,xb,yb,label,'逐次采集均值 ('+unit+')',False,calibration=True)
        _,R=self._axis(p,lower,xb,rb,label,'残差 ('+unit+')',True,True,calibration=True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        order=np.argsort(x)
        p.setPen(QPen(QColor(ACCENT),1.55))
        p.drawPath(_path(X(x[order]),Y(pred[order])))
        for i,v in enumerate(x):
            color = self.color_index.get(f['dataset_ids'][i], i)
            c=QColor(COLORS[color % len(COLORS)])
            p.setPen(QPen(QColor('#a6bec9'),1))
            p.drawLine(QPointF(X(v),R(0)),QPointF(X(v),R(res[i])))
            p.setPen(QPen(QColor('white'),1))
            p.setBrush(c)
            p.drawEllipse(QPointF(X(v),Y(y[i])),4.5,4.5)
            p.drawEllipse(QPointF(X(v),R(res[i])),3.5,3.5)

    def paintEvent(self, event):
        if self.width()<8 or self.height()<8:
            return
        if self._frozen_frame is not None:
            # Scale the complete snapshot, including both axes. No new ticks
            # or input mapping are computed while the measurement is frozen.
            p=QPainter(self)
            try:
                p.drawPixmap(self.rect(),self._frozen_frame)
            finally:
                p.end()
            return
        scale=self.devicePixelRatioF()
        if self._buffer is None or self._buffer.devicePixelRatio()!=scale:
            pix=QPixmap(ceil(self.width()*scale),ceil(self.height()*scale))
            pix.setDevicePixelRatio(scale)
            pix.fill(QColor('white'))
            p=QPainter(pix)
            try:
                self._base(p)
            except (TypeError,ValueError,ArithmeticError,IndexError,KeyError,RuntimeError) as exc:
                self.error='无法绘制预览：'+str(exc)
                p.fillRect(pix.rect(),QColor('white'))
                p.setPen(QColor('#9e393a'))
                p.drawText(QRectF(10.,10.,self.width()-20,self.height()-20),CENTER|Qt.TextFlag.TextWordWrap,self.error)
            finally:
                p.end()
            self._buffer=pix
        p=QPainter(self)
        try:
            p.drawPixmap(0,0,self._buffer)
            if not self.error and not self.fit and self.start is not None and self.end is not None:
                self._window_overlay(p)
        finally:
            p.end()

    def _px(self,x):
        return self._rect.left()+(x-self.view[0])/(self.view[1]-self.view[0])*self._rect.width()

    def _coord(self,x,clip=True):
        v=(x-self._rect.left())/self._rect.width()
        if clip:
            v=max(0.,min(v,1.))
        return self.view[0]+v*(self.view[1]-self.view[0])

    def _window_overlay(self,p):
        rect=self._rect
        x0,x1=self._px(self.start),self._px(self.end)
        if not isfinite(x0) or not isfinite(x1) or x1<rect.left() or x0>rect.right() or x0>=x1:
            return
        left,right=max(x0,rect.left()),min(x1,rect.right())
        p.fillRect(QRectF(left,rect.top(),right-left,rect.height()),QColor(22,124,132,24))
        p.setPen(QPen(QColor(ACCENT),1.15))
        for x in [x0,x1]:
            if rect.left()<=x<=rect.right():
                p.drawLine(QPointF(x,rect.top()),QPointF(x,rect.bottom()))
                p.fillRect(QRectF(x-3,rect.center().y()-9,6,18),QColor(ACCENT))
        text=number(self.start)+' – '+number(self.end)+' '+unit_text(self.xunit)
        w=p.fontMetrics().horizontalAdvance(text)+14
        if self.width()>=w+16:
            x=min(self.width()-w-5,max(5.,(left+right-w)/2))
            p.fillRect(QRectF(x,17,w,16),QColor('#e6f3f3'))
            p.drawText(QRectF(x,17,w,16),CENTER,text)

    def zoom(self, factor, anchor=None):
        if self._frozen_frame is not None or self.error or self.fit or factor<=0 or not isfinite(factor):
            return
        lo,hi=self.view
        x=(hi+lo)*.5 if anchor is None else min(hi,max(lo,anchor))
        a,b=max(self._extent[0],x-(x-lo)*factor),min(self._extent[1],x+(hi-x)*factor)
        if b-a>max((self._extent[1]-self._extent[0])*1e-10,0):
            self.view=a,b
            self._invalidate()

    def pan(self, fraction):
        if self._frozen_frame is not None or self.error or self.fit or not isfinite(fraction):
            return
        lo,hi=self.view
        dx=max(self._extent[0]-lo,min(self._extent[1]-hi,(hi-lo)*fraction))
        self.view=lo+dx,hi+dx
        self._invalidate()

    def reset_zoom(self):
        if self._frozen_frame is not None:
            return
        self.view=self._extent
        self._invalidate()

    def wheelEvent(self,event):
        if not self.fit and not self.error:
            self.zoom(.8 if event.angleDelta().y()>0 else 1.25,self._coord(event.position().x()))
            event.accept()

    def mouseDoubleClickEvent(self,event):
        self.drag=None
        self.reset_zoom()

    def mousePressEvent(self,event):
        if self._frozen_frame is not None or self.fit or self.error or not self._rect.contains(event.position()):
            return
        if event.button() in (Qt.MouseButton.RightButton,Qt.MouseButton.MiddleButton):
            mode='pan'
        elif event.button()==Qt.MouseButton.LeftButton:
            if not self.window_editable:
                self.feedback.emit('当前正在计算，仍可缩放和平移；选窗暂不可修改。')
                return
            if self.snap and self.reference is None:
                self.feedback.emit('无可见且已勾选的吸附基准；未调整区间。')
                return
            mode='draw'
            if (self.start is not None and self.end is not None
                    and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)):
                x=event.position().x()
                a,b=self._px(self.start),self._px(self.end)
                if min(abs(x-a),abs(x-b))<=6:
                    mode='left' if abs(x-a)<=abs(x-b) else 'right'
                elif (a < x < b and (self.start > self._extent[0] or self.end < self._extent[1])):
                    mode='move'
        else:
            return
        self.drag=(mode,event.position().x(),self.start,self.end,self.view)
        self.setCursor(Qt.CursorShape.ClosedHandCursor if mode in ('pan','move') else Qt.CursorShape.SizeHorCursor)

    def _move(self,x):
        mode,x0,old_a,old_b,view=self.drag
        if mode=='pan':
            self.view=view
            self.pan((x0-x)/self._rect.width())
            return
        value=self._coord(x)
        if mode=='draw':
            a,b=sorted((self._coord(x0),value))
        elif mode=='move':
            shift=min(self._extent[1]-old_b,max(self._extent[0]-old_a,value-self._coord(x0)))
            a,b=old_a+shift,old_b+shift
        elif mode=='left':
            a,b=value,old_b
        else:
            a,b=old_a,value
        if self.snap and self.reference is not None:
            if mode!='right':
                a=self.reference.nearest(a)
            if mode!='left':
                b=self.reference.nearest(b)
        if a is not None and b is not None and a < b:
            self.set_window(a,b)

    def mouseMoveEvent(self,event):
        if self.drag:
            self._move(event.position().x())
        elif not self.fit and self.window_editable and self._rect.contains(event.position()):
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.unsetCursor()

    def mouseReleaseEvent(self,event):
        if not self.drag:
            return
        mode,x0,a,b,_=self.drag
        x=event.position().x()
        if abs(x-x0)>=1:
            self._move(x)
        else:
            self.set_window(a,b)
        self.drag=None
        self.unsetCursor()
        if mode!='pan' and (self.start,self.end)!=(a,b) and self.start is not None and self.end is not None:
            self.intervalChanged.emit(self.start,self.end)
