import uvicorn

if __name__ == "__main__":
    uvicorn.run("studio.app:app", host="127.0.0.1", port=8767, access_log=False)
