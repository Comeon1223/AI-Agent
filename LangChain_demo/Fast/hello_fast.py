from fastapi import FastAPI

app = FastAPI()


@app.get("/")
async def root():
    """根路径，返回欢迎信息"""
    return {"message": "Hello World"}


@app.get("/items/{item_id}")
async def read_item(item_id: int, q: str | None = None):
    """根据 ID 获取条目，支持可选的查询参数 q"""
    return {"item_id": item_id, "q": q}