const databaseName = process.env.MONGO_INITDB_DATABASE || "lde";
const username = process.env.MONGO_APP_USERNAME;
const password = process.env.MONGO_APP_PASSWORD;

if (!username || !password) {
    throw new Error("MONGO_APP_USERNAME and MONGO_APP_PASSWORD are required");
}

const applicationDatabase = db.getSiblingDB(databaseName);
const roles = [{ role: "readWrite", db: databaseName }];

if (applicationDatabase.getUser(username)) {
    applicationDatabase.updateUser(username, { pwd: password, roles });
} else {
    applicationDatabase.createUser({ user: username, pwd: password, roles });
}