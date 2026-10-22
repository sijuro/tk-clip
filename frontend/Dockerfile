# Prototipo visual de campañas. En la Fase 2 el backend `control` servirá el
# build de esta misma app, pero de momento corre Vite para poder verla aislada.
FROM node:20-alpine

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

EXPOSE 5173

CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
