"""Estructuras de una venta (factura, boleta o nota de venta) leída de comercial.ventas."""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class DetalleVenta:
    codigo_producto: str
    nombre_producto: str
    cantidad: float
    precio_producto: float
    unidad_medida: str
    total_impuestos_bolsa_plastica: float
    desc_individual: float
    desc_porcentaje: float
    sub_total: float
    monto_total: float
    igv: float
    igv_descuento: float
    descuento_total: float

    def __post_init__(self):
        # psycopg2 devuelve Decimal: se normaliza todo a float para los cálculos.
        self.cantidad = float(self.cantidad)
        self.precio_producto = float(self.precio_producto)
        self.total_impuestos_bolsa_plastica = float(self.total_impuestos_bolsa_plastica)
        self.desc_individual = float(self.desc_individual)
        self.desc_porcentaje = float(self.desc_porcentaje)
        self.sub_total = float(self.sub_total)
        self.monto_total = float(self.monto_total)
        self.igv = float(self.igv)
        self.igv_descuento = float(self.igv_descuento) if self.igv_descuento else 0.0
        self.descuento_total = float(self.descuento_total)


@dataclass
class Venta:
    id_venta: int = 0
    serie_documento: str = ''
    numero_documento: int = 0
    fecha_venta: datetime | None = None
    codigo_tipo_documento: str = ''
    codigo_tipo_documento_identidad: str = ''
    documento_cliente: str = ''
    nombre_cliente: str = ''
    direccion_cliente: str = ''
    total_venta: float = 0.0
    vendedor: str = ''
    forma_pago: str = ''
    punto_venta: str = ''
    descuentos: float = 0.0
    igv: float = 0.0
    codigo_condicion_de_pago: int = 1
    numero_placa: str | None = None
    # Acumulados a partir del detalle (ver agregar_detalle)
    total_bolsa_plastica: float = 0.0
    total_descuentos: float = 0.0
    total_gratuito: float = 0.0
    suma_subtotales: float = 0.0
    detalle_ventas: list[DetalleVenta] = field(default_factory=list)

    @property
    def referencia(self) -> str:
        return f'{self.serie_documento}-{self.numero_documento}'

    def agregar_detalle(self, detalle: DetalleVenta) -> None:
        self.detalle_ventas.append(detalle)
        subtotal = detalle.cantidad * detalle.precio_producto
        self.total_bolsa_plastica += detalle.total_impuestos_bolsa_plastica
        self.total_descuentos += detalle.desc_individual
        self.suma_subtotales += subtotal
        if detalle.monto_total == 0:
            self.total_gratuito += subtotal
