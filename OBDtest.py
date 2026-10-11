import obd

connection = obd.OBD("socket://127.0.0.1:35000", baudrate=38400, fast=False)

print(connection.status())
print(connection.query(obd.commands.RPM))
print(connection.query(obd.commands.SPEED))
print(connection.query(obd.commands.COOLANT_TEMP))