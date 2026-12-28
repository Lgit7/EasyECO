"""Bounded, direction-aware top-layer routing fallback. Coordinates are mil."""
import heapq
import math
from itertools import count

DIRECTIONS = ((1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1),(0,-1),(1,-1))


def simplify(points):
    result = []
    for p in points:
        if result and math.dist(p,result[-1]) < 1e-6:
            continue
        if len(result) >= 2:
            a,b = result[-2:]
            u,v = b[0]-a[0], b[1]-a[1]
            x,y = p[0]-b[0], p[1]-b[1]
            dot = u*x+v*y
            cross = abs(u*y-v*x)
            if dot <= 0 or cross > dot + 1e-6:
                return None
            if cross < 1e-6:
                result.pop()
        result.append(p)
    return result


def search(start, end, step, area, obstacles, tracks, margin, spacing, finish, limit=45000):
    """Weighted A* with conservative raster, bend penalty and exact endpoint joins.

    Every returned path still goes through the caller's continuous clearance check.
    """
    import numpy as np
    import shapely
    x0,y0 = start
    extra = 24*step
    left,bottom,right,top = area.bounds
    lo_x = math.ceil((max(left,min(x0,end[0])-extra)-x0)/step)
    lo_y = math.ceil((max(bottom,min(y0,end[1])-extra)-y0)/step)
    hi_x = math.floor((min(right,max(x0,end[0])+extra)-x0)/step)
    hi_y = math.floor((min(top,max(y0,end[1])+extra)-y0)/step)
    nx,ny = hi_x-lo_x+1,hi_y-lo_y+1
    if nx<=0 or ny<=0 or nx*ny>500000 or not area.contains(shapely.Point(start)):
        return
    occupied = np.zeros((nx,ny),dtype=bool)
    for shape in obstacles:
        l,b,r,t = shape.bounds
        i=max(0,math.ceil((l-margin-x0)/step)-lo_x)
        j=max(0,math.ceil((b-margin-y0)/step)-lo_y)
        k=min(nx,math.floor((r+margin-x0)/step)-lo_x+1)
        m=min(ny,math.floor((t+margin-y0)/step)-lo_y+1)
        if i<k and j<m:
            occupied[i:k,j:m]=True
    if tracks:
        xs=x0+np.arange(lo_x,hi_x+1)*step
        ys=y0+np.arange(lo_y,hi_y+1)*step
        for track in tracks:
            occupied |= shapely.intersects_xy(track.buffer(spacing),xs[:,None],ys[None,:])
    def free(i,j):
        return lo_x<=i<=hi_x and lo_y<=j<=hi_y and not occupied[i-lo_x,j-lo_y]
    if not free(0,0):
        return
    root=(0,0,-1)
    serial=count()
    queue=[(0,next(serial),0,root)]
    best={root:0}
    parent={root:None}
    for _ in range(limit):
        if not queue:
            break
        _,_,cost,state=heapq.heappop(queue)
        if cost!=best[state]:
            continue
        i,j,heading=state
        point=(x0+i*step,y0+j*step)
        if math.dist(point,end)<=step*4:
            chain=[]
            current=state
            while current is not None:
                x,y,_=current
                chain.append((x0+x*step,y0+y*step))
                current=parent[current]
            chain.reverse()
            for tail in ([[end]] if point==end else finish(point,end,step)):
                candidate=simplify(chain[:-1]+tail)
                if candidate and len(candidate)>=2 and candidate[-1]==end:
                    yield candidate
        for direction in (range(8) if heading<0 else (heading,(heading+1)%8,(heading-1)%8)):
            dx,dy=DIRECTIONS[direction]
            u,v=i+dx,j+dy
            if not free(u,v) or (dx and dy and not (free(i+dx,j) and free(i,j+dy))):
                continue
            key=(u,v,direction)
            g=cost+math.hypot(dx,dy)+(1.5 if heading not in (-1,direction) else 0)
            if g>=best.get(key,math.inf):
                continue
            best[key]=g
            parent[key]=state
            x=abs(x0+u*step-end[0])/step
            y=abs(y0+v*step-end[1])/step
            h=max(x,y)+(math.sqrt(2)-1)*min(x,y)
            heapq.heappush(queue,(g+1.15*h,next(serial),g,key))
