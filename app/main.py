
from fastapi import FastAPI, UploadFile, File

app = FastAPI()

@app.post("/upload")
async def upload_file(file: UploadFile = File(...)):

    # 1. 获取文件名称
    filename = file.filename

    # 2. 读取文件内容
    content = await file.read()

    # 3. 获取文件大小
    size = len(content)

    # 4. 返回结果
    return {
        "filename": filename,
        "size": size,
        "message": "文件读取成功"
    }
