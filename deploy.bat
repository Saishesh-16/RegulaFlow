@echo off
echo Pushing RegulaFlow to GitHub...
git add .
git commit -m "Add deployment configs for competition"
git remote add origin https://github.com/Saishesh-16/RegulaFlow.git
git branch -M main
git push -f origin main
echo.
echo Done! Now go to railway.app to deploy
pause
